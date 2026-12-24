#!/usr/bin/env bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y ca-certificates curl openssl docker.io docker-buildx docker-compose-v2
systemctl enable --now docker
install -d -m 0750 -o ubuntu -g ubuntu /opt/property-ledger
