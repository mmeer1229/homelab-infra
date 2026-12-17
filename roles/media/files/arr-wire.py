#!/usr/bin/env python3
"""Connect Prowlarr, Sonarr and Radarr to each other, to NZBGet and to Jellyfin through their APIs.

Settings come from the JSON file named as the first argument (it holds secrets). Prints "changed" if anything was added.
shortcut: only adds what is missing and never updates existing entries (except Prowlarr's app links,
which it repairs), so a changed password must be edited in the app's UI (or the entry deleted so the next run re-adds it).
"""
import json, re, sys, time, urllib.error, urllib.parse, urllib.request

cfg = json.load(open(sys.argv[1]))
PROWLARR_URL = 'http://gluetun:9696'  # Prowlarr shares gluetun's network, so that's its name to other apps
changed = False


def wait(fn):
    deadline = time.time() + 180  # apps take a while on first start
    while True:
        try:
            return fn()
        except (OSError, AttributeError):
            if time.time() > deadline:
                raise
            time.sleep(3)


def api_key(app):
    return wait(lambda: re.search(r'<ApiKey>([^<]+)', open(f"{cfg['appdata']}/{app}/config.xml").read()).group(1))


def http(url, method, body, headers, fail_ok=False):
    """fail_ok: return None on a 4xx instead of exiting."""
    def go():
        req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={**headers, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                return json.loads(data) if data else {}
        except urllib.error.HTTPError as e:
            if e.code >= 500 or e.code == 401:  # still starting up
                raise OSError(e.code)
            if fail_ok:
                return None
            err = re.sub(r'"attemptedValue":\s*"[^"]*"', '"attemptedValue": "***"', e.read().decode())  # may echo a secret
            sys.exit(f'{method} {url.split("?")[0]}: {e.code} {err[:800]}')
    return wait(go)


def call(app, port, ver, method, path, body=None, fail_ok=False):
    return http(f'http://localhost:{port}/api/{ver}/{path}', method, body, {'X-Api-Key': api_key(app)}, fail_ok)


def jf(method, path, body=None, token=None):
    auth = 'MediaBrowser Client="arr-wire", Device="homelab", DeviceId="arr-wire", Version="1"'
    return http(f'http://localhost:8096{path}', method, body, {'Authorization': auth + (f', Token="{token}"' if token else '')})


def set_fields(item, values):
    for f in item['fields']:
        if f['name'] in values:
            f['value'] = values[f['name']]
    return item


def pick(schema, **match):
    return next(s for s in schema if all(s.get(k) == v for k, v in match.items()))


def ensure(app, port, ver, kind, name, build):
    """Add item `name` to /api/<ver>/<kind> unless one with that name exists."""
    global changed
    if any(i['name'] == name for i in call(app, port, ver, 'GET', kind)):
        return
    item = build(call(app, port, ver, 'GET', f'{kind}/schema'))
    item.update(name=name, enable=True)
    call(app, port, ver, 'POST', f'{kind}?forceSave=true', item)  # forceSave: CI has no real servers to test against
    changed = True


# Jellyfin: admin (fresh installs only), an API key for Sonarr/Radarr, and libraries that watch their folders.
if not jf('GET', '/System/Info/Public')['StartupWizardCompleted']:
    jf('POST', '/Startup/Configuration', {'UICulture': 'en-US', 'MetadataCountryCode': 'US', 'PreferredMetadataLanguage': 'en'})
    jf('GET', '/Startup/User')  # creates the first user, which the next call names
    jf('POST', '/Startup/User', {'Name': cfg['jellyfin_user'], 'Password': cfg['jellyfin_password']})
    jf('POST', '/Startup/Complete')
    changed = True
auth = jf('POST', '/Users/AuthenticateByName', {'Username': cfg['jellyfin_user'], 'Pw': cfg['jellyfin_password']})
token, user = auth['AccessToken'], auth['User']
# English audio over the release's default track (some WEB-DLs put a dub first).
audio = {'AudioLanguagePreference': 'eng', 'PlayDefaultAudioTrack': False}
if any(user['Configuration'].get(k) != v for k, v in audio.items()):
    jf('POST', f"/Users/Configuration?userId={user['Id']}", {**user['Configuration'], **audio}, token)
    changed = True
if not any(k['AppName'] == 'arr-wire' for k in jf('GET', '/Auth/Keys', token=token)['Items']):
    jf('POST', '/Auth/Keys?app=arr-wire', token=token)
    changed = True
jellyfin_key = next(k['AccessToken'] for k in jf('GET', '/Auth/Keys', token=token)['Items'] if k['AppName'] == 'arr-wire')
libraries = jf('GET', '/Library/VirtualFolders', token=token)
for name, kind, folder in (('Movies', 'movies', '/data/media/movies'), ('TV Shows', 'tvshows', '/data/media/tv')):
    lib = next((l for l in libraries if l['Name'] == name), None)
    if lib is None:
        q = urllib.parse.urlencode({'name': name, 'collectionType': kind, 'paths': folder, 'refreshLibrary': 'false'})
        jf('POST', f'/Library/VirtualFolders?{q}', {'LibraryOptions': {'EnableRealtimeMonitor': True}}, token)
        changed = True
    elif not lib['LibraryOptions'].get('EnableRealtimeMonitor'):
        jf('POST', '/Library/VirtualFolders/LibraryOptions', {'Id': lib['ItemId'], 'LibraryOptions': {**lib['LibraryOptions'], 'EnableRealtimeMonitor': True}}, token)
        changed = True

QUIET_EVENTS = {'Grab', 'SeriesAdd', 'HealthIssue', 'HealthRestored', 'ApplicationUpdate'}  # nothing new on disk


def jellyfin_link(s):
    """Tell Jellyfin to rescan just the changed item on every import, upgrade, rename or delete."""
    s.update({'on' + k[10:]: True for k, v in list(s.items()) if k.startswith('supportsOn') and v and k[10:] not in QUIET_EVENTS})
    return set_fields(s, {'host': 'jellyfin', 'port': 8096, 'apiKey': jellyfin_key, 'updateLibrary': True, 'notify': False})


for app, port, folder, category in (('sonarr', 8989, '/data/media/tv', 'tv'), ('radarr', 7878, '/data/media/movies', 'movies')):
    if not any(r['path'].rstrip('/') == folder for r in call(app, port, 'v3', 'GET', 'rootfolder')):
        call(app, port, 'v3', 'POST', 'rootfolder', {'path': folder})
        changed = True
    mm = call(app, port, 'v3', 'GET', 'config/mediamanagement')
    if mm['minimumFreeSpaceWhenImporting'] != int(cfg['min_free_mb']):
        call(app, port, 'v3', 'PUT', 'config/mediamanagement', {**mm, 'minimumFreeSpaceWhenImporting': int(cfg['min_free_mb'])})
        changed = True
    ensure(app, port, 'v3', 'downloadclient', 'nzbget', lambda s, c=category: set_fields(pick(s, implementation='Nzbget'), {
        'host': 'gluetun', 'port': 6789, 'username': 'nzbget', 'password': cfg['nzbget_password'],
        'tvCategory': c, 'movieCategory': c}))
    ensure(app, port, 'v3', 'notification', 'jellyfin', lambda s: jellyfin_link(pick(s, implementation='MediaBrowser')))

if cfg['indexer_name']:  # empty in CI: Prowlarr checks the key with the indexer even with forceSave
    ensure('prowlarr', 9696, 'v1', 'indexer', cfg['indexer_name'], lambda s: set_fields(
        {**pick(s, name=cfg['indexer_name']), 'appProfileId': 1}, {'apiKey': cfg['indexer_api_key']}))

# Prowlarr finds Sonarr/Radarr through the tunnel's DNS, so these need the VPN up (CI has a fake one).
for app, port in (('sonarr', 8989), ('radarr', 7878)):
    ensure('prowlarr', 9696, 'v1', 'applications', app.capitalize(), lambda s, a=app, p=port: set_fields(
        {**pick(s, implementation=a.capitalize()), 'syncLevel': 'fullSync'},
        {'prowlarrUrl': PROWLARR_URL, 'baseUrl': f'http://{a}:{p}', 'apiKey': api_key(a)}))

# Repair links that broke: an old Prowlarr address, or the app's API key was regenerated (its test fails).
for a in call('prowlarr', 9696, 'v1', 'GET', 'applications'):
    f = {x['name']: x for x in a['fields']}
    if f['prowlarrUrl']['value'] != PROWLARR_URL or call('prowlarr', 9696, 'v1', 'POST', 'applications/test', a, fail_ok=True) is None:
        f['prowlarrUrl']['value'] = PROWLARR_URL
        f['apiKey']['value'] = api_key(a['implementation'].lower())
        call('prowlarr', 9696, 'v1', 'PUT', f"applications/{a['id']}?forceSave=true", a)
        changed = True

print('changed' if changed else 'ok')
