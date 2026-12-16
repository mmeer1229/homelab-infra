# homelab-infra

[![lint](https://github.com/mmeer1229/homelab-infra/actions/workflows/lint.yml/badge.svg)](https://github.com/mmeer1229/homelab-infra/actions/workflows/lint.yml)

Configuration for my homelab: a Lenovo Yoga laptop running Ubuntu Server 26.04 LTS, managed with Ansible.

## How it deploys (pull-based GitOps)
The host configures itself. A systemd timer runs `ansible-pull` every 30 minutes: it fetches `main` from this repo and applies `local.yml`.
- Nothing pushes into the host and no ports are opened to the internet
- No self-hosted CI runner, so pull requests from forks can never run code on the host
- CI on GitHub-hosted runners: `ansible-lint`, plus applying the playbook to a fresh Ubuntu VM twice (must succeed, then change nothing)
- `main` is protected: changes land by pull request only after both checks pass. A bad change that still gets through is undone by reverting it, because the host pulls; the pull is outbound, so it works even if the change locked out SSH

## What it sets up
`roles/base`:
- SSH: key-only login, no root
- UFW: default deny incoming, SSH allowed only from the home network
- Laptop as a server: lid close ignored, Wi-Fi power saving off, battery capped at ~60% (Lenovo conservation mode)
- The ansible-pull timer itself
- `vault-encrypt`, a helper that encrypts a secret for this repo

`roles/media`:
- Docker from Docker's apt repo, run through a Compose project at `/opt/media`
- Jellyfin on port 8096 (home network only, no port forwards), with Intel GPU transcoding when there is a GPU
- TRaSH Guides layout under `/srv/data` (`media/` and `downloads/` on one filesystem so hardlinks work), app config under `/srv/appdata`
- gluetun: a WireGuard VPN tunnel for the download client
- NZBGet and Prowlarr inside gluetun's network, so they have no network if the tunnel drops; web UIs on ports 6789 and 9696
- Prowlarr (9696), Sonarr (8989), Radarr (7878): `arr-wire.py` connects them through their APIs (indexer in Prowlarr, synced to Sonarr and Radarr; NZBGet as their download client; root folders; Jellyfin libraries, and a Jellyfin connection so each import shows up right away)
- Seerr (5055) for requests, signing in with Jellyfin accounts
- Netdata (19999, home network only) for monitoring, with no extra privileges and Docker access only through a read-only proxy: stock alerts plus disk space, stopped containers and battery draining, sent to a phone through ntfy (topic vaulted)
- smartd on the host for NVMe health, alerting through the same ntfy topic
- Admin UIs (NZBGet, Prowlarr, Sonarr, Radarr) are reachable from the home network, each behind its own login; nothing is port-forwarded

## Secrets
The repo is public, so `vars/secrets.yml` is a fully encrypted ansible-vault file: credentials and also which providers are used. The vault password exists only on the homelab (`/root/.vault-pass`), so the file is useless to anyone else. `sudo vault-encrypt <var_name>` on the homelab encrypts a new value for adding to it without it ever showing on screen. CI can't decrypt it, so it swaps in throwaway values.

Coming next: k3s with Flux/Argo CD; later k3s with Flux/Argo CD.

## Bootstrap a fresh host
After a base Ubuntu Server install with SSH:
```sh
curl -fsSL https://raw.githubusercontent.com/mmeer1229/homelab-infra/main/bootstrap.sh | sudo sh
```

## Operate
```sh
systemctl list-timers ansible-pull.timer   # next run
journalctl -u ansible-pull -n 50           # last run's output
sudo systemctl start ansible-pull          # apply now
```
