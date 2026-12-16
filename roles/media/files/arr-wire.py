#!/usr/bin/env python3
"""Connect Prowlarr, Sonarr and Radarr to each other and to NZBGet through their APIs.

Settings come from the JSON file named as the first argument (it holds secrets). Prints "changed" if anything was added.
shortcut: only adds what is missing and never updates existing entries (except Prowlarr's app links,
which it repairs), so a changed password must be edited in the app's UI (or the entry deleted so the next run re-adds it).
"""
import json, re, sys, time, urllib.error, urllib.request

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


def call(app, port, ver, method, path, body=None, fail_ok=False):
    """fail_ok: return None on a 4xx instead of exiting."""
    def go():
        req = urllib.request.Request(
            f'http://localhost:{port}/api/{ver}/{path}', method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={'X-Api-Key': api_key(app), 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code >= 500 or e.code == 401:  # still starting up
                raise OSError(e.code)
            if fail_ok:
                return None
            err = re.sub(r'"attemptedValue":\s*"[^"]*"', '"attemptedValue": "***"', e.read().decode())  # may echo a secret
            sys.exit(f'{app} {method} {path}: {e.code} {err[:800]}')
    return wait(go)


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

if cfg['indexer_name']:  # empty in CI: Prowlarr checks the key with the indexer, and its app entries need
    # the tunnel's DNS to find Sonarr/Radarr; CI has no tunnel (and with no indexer they'd sync nothing anyway)
    ensure('prowlarr', 9696, 'v1', 'indexer', cfg['indexer_name'], lambda s: set_fields(
        {**pick(s, name=cfg['indexer_name']), 'appProfileId': 1}, {'apiKey': cfg['indexer_api_key']}))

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
