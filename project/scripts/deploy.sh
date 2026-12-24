#!/usr/bin/env bash
set -euo pipefail

root_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
terraform_dir="$root_dir/infra"
host="$(terraform -chdir="$terraform_dir" output -raw public_ip)"
ssh_user="$(terraform -chdir="$terraform_dir" output -raw ssh_user)"
app_url="$(terraform -chdir="$terraform_dir" output -raw app_url)"
private_key="${SSH_PRIVATE_KEY_PATH:-$HOME/.ssh/property-ledger-lightsail}"
ssh_options=(-i "$private_key" -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15)
remote="$ssh_user@$host"

if [[ ! -f "$private_key" ]]; then
  printf 'SSH private key not found: %s\n' "$private_key" >&2
  exit 1
fi

printf 'Waiting for cloud-init on %s…\n' "$host"
ssh "${ssh_options[@]}" "$remote" 'sudo cloud-init status --wait && test -d /opt/property-ledger'

# Transfer application sources independently of the Terraform lifecycle and keep the host .env.
cd "$root_dir"
COPYFILE_DISABLE=1 tar --exclude='__pycache__' --exclude='*.pyc' -czf - \
  Dockerfile .dockerignore compose.yaml backend/requirements.txt backend/app \
  frontend/package.json frontend/package-lock.json frontend/index.html \
  frontend/src frontend/tsconfig.json frontend/vite.config.ts data/properties.csv data/messy-properties.csv \
  | ssh "${ssh_options[@]}" "$remote" 'cd /opt/property-ledger && tar -xzf -'

ssh "${ssh_options[@]}" "$remote" 'bash -s' <<'REMOTE'
set -euo pipefail
cd /opt/property-ledger
if [[ ! -f .env ]]; then
  umask 077
  printf 'POSTGRES_PASSWORD=%s\nAPP_PORT=80\n' "$(openssl rand -hex 32)" > .env
fi
sudo docker compose --project-name property-ledger up -d --build --wait
curl --fail --silent --show-error http://127.0.0.1/api/health
REMOTE

printf '\nVerifying public health endpoint…\n'
curl --fail --silent --show-error --retry 5 --retry-delay 2 "$app_url/api/health"
printf '\nApplication: %s\n' "$app_url"
