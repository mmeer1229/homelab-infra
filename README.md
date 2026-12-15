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
- gluetun: a Mullvad WireGuard tunnel for the download client, which will run inside it so it has no network if the tunnel drops

## Secrets
The repo is public, so secrets live in `vars/secrets.yml` encrypted with ansible-vault. The vault password exists only on the homelab (`/root/.vault-pass`), so the encrypted values are useless to anyone else. To add one, run `sudo vault-encrypt <var_name>` on the homelab and paste the output into `vars/secrets.yml`. CI can't decrypt them, so it substitutes throwaway values.

Coming next: NZBGet inside gluetun, then Seerr, Prowlarr, Sonarr and Radarr; later k3s with Flux/Argo CD.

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
