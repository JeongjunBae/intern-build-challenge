#!/usr/bin/env bash
set -euo pipefail

root_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
terraform_dir="$root_dir/infra"
host="$(terraform -chdir="$terraform_dir" output -raw public_ip)"
ssh_user="$(terraform -chdir="$terraform_dir" output -raw ssh_user)"
app_url="$(terraform -chdir="$terraform_dir" output -raw app_url)"
app_domain="${app_url#https://}"
if [[ "$app_domain" == "$host" ]]; then
  app_domain=""
fi
private_key="${SSH_PRIVATE_KEY_PATH:-$HOME/.ssh/property-ledger-lightsail}"
ssh_options=(-i "$private_key" -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15)
remote="$ssh_user@$host"

if [[ ! -f "$private_key" ]]; then
  printf 'SSH private key not found: %s\n' "$private_key" >&2
  exit 1
fi

printf 'Waiting for cloud-init on %s…\n' "$host"
ssh "${ssh_options[@]}" "$remote" 'if ! sudo cloud-init status --wait; then
  printf "Cloud-init reported an error. Checking deployment prerequisites.\n" >&2
fi
test -w /opt/property-ledger && sudo docker compose version >/dev/null && sudo docker info >/dev/null'

# Transfer application sources independently of the Terraform lifecycle and keep the host .env.
cd "$root_dir"
COPYFILE_DISABLE=1 tar --exclude='__pycache__' --exclude='*.pyc' -czf - \
  Dockerfile .dockerignore compose.yaml infra/compose.aws.yaml backend/requirements.txt backend/app \
  frontend/package.json frontend/package-lock.json frontend/index.html \
  frontend/src frontend/tsconfig.json frontend/vite.config.ts data/properties.csv data/messy-properties.csv \
  | ssh "${ssh_options[@]}" "$remote" 'cd /opt/property-ledger && flock .deploy.lock tar -xzf -'

ssh "${ssh_options[@]}" "$remote" "bash -s -- '$host' '$app_domain'" <<'REMOTE'
set -euo pipefail
cd /opt/property-ledger
exec 9>.deploy.lock
flock 9
if [[ ! -f .env ]]; then
  umask 077
  printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 32)" > .env
fi
sudo env PUBLIC_IP="$1" APP_DOMAIN="$2" docker compose --project-name property-ledger \
  -f compose.yaml -f infra/compose.aws.yaml up -d --build --wait
REMOTE

printf '\nVerifying public health endpoint…\n'
curl --fail --silent --show-error --connect-timeout 5 --max-time 10 \
  --retry 12 --retry-delay 5 --retry-all-errors "$app_url/api/health"
printf '\nApplication: %s\n' "$app_url"
