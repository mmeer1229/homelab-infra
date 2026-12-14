#!/bin/sh
# One-time setup on a fresh Ubuntu host: run as root. After this, the ansible-pull timer keeps it in sync.
set -eu
apt-get update
apt-get install -y ansible git
ansible-pull -U https://github.com/mmeer1229/homelab-infra.git -C main -d /var/lib/ansible-pull local.yml
