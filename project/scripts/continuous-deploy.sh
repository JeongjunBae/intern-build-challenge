#!/usr/bin/env bash
set -euo pipefail
umask 027

deploy_root=/opt/property-ledger
repository="${DEPLOY_REPOSITORY:?Set DEPLOY_REPOSITORY to the public GitHub owner/repository}"
public_ip="${PUBLIC_IP:?Set PUBLIC_IP to the Lightsail static IPv4 address}"
app_domain="${APP_DOMAIN:-}"
app_url="https://${app_domain:-$public_ip}"
git_url="https://github.com/$repository.git"
branch_ref=refs/heads/main

cd "$deploy_root"
exec 9>.deploy.lock
flock -n 9 || exit 0

revision="$(git ls-remote --exit-code --refs "$git_url" "$branch_ref" | cut -f 1)"
[[ "$revision" =~ ^[0-9a-f]{40}$ ]]
previous=manual
if [[ -f .deployed-revision ]]; then
  read -r previous < .deployed-revision
  [[ "$previous" =~ ^[0-9a-f]{40}$ ]]
fi
running="$(sudo docker inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' property-ledger-app-1 2>/dev/null || true)"
if [[ "$revision" == "$previous" && "$revision" == "$running" ]]; then
  exit 0
fi

check_url="https://api.github.com/repos/$repository/actions/workflows/ci.yml/runs?branch=main&event=push&status=success&head_sha=$revision&per_page=10"
passing_run="$(curl --fail --silent --show-error --connect-timeout 5 --max-time 12 "$check_url" |
  python3 -c '
import json
import sys

revision, repository = sys.argv[1:]
for run in json.load(sys.stdin)["workflow_runs"]:
    if (run["head_sha"] == revision and run["head_branch"] == "main"
            and run["head_repository"]["full_name"].casefold() == repository.casefold()
            and run["event"] == "push" and run["conclusion"] == "success"):
        print(run["html_url"])
        break
' "$revision" "$repository")"
if [[ -z "$passing_run" ]]; then
  printf 'Waiting for successful CI for %s.\n' "$revision"
  exit 0
fi

git_dir="$deploy_root/deploy-repository.git"
release_dir="$deploy_root/releases/$revision"
if [[ ! -d "$git_dir" ]]; then
  git init --quiet --bare "$git_dir"
fi
git -C "$git_dir" fetch --quiet --depth=1 "$git_url" "$branch_ref"
if [[ "$(git -C "$git_dir" rev-parse FETCH_HEAD)" != "$revision" ]]; then
  printf 'Main changed while checking CI. The next poll will check the new revision.\n'
  exit 0
fi
mkdir -p "$release_dir"
# The image runs as a non-root user and needs to read the checked-in source files.
(
  umask 022
  git -C "$git_dir" -c tar.umask=0022 archive "$revision:project" | tar -xf - -C "$release_dir"
)

compose_release() {
  local release_revision="$1" build_mode="$2"
  local path="$deploy_root/releases/$release_revision" image="property-ledger-app:$release_revision"
  if [[ "$release_revision" == manual ]]; then
    path="$deploy_root"
    image=property-ledger-app
  fi
  sudo env PUBLIC_IP="$public_ip" APP_DOMAIN="$app_domain" APP_IMAGE="$image" APP_REVISION="$release_revision" \
    docker compose --project-name property-ledger --env-file "$deploy_root/.env" \
    -f "$path/compose.yaml" -f "$path/infra/compose.aws.yaml" \
    up -d "$build_mode" --wait --wait-timeout 120
}

check_health() {
  curl --fail --silent --show-error --connect-timeout 5 --max-time 10 \
    --retry 5 --retry-delay 3 --retry-all-errors "$app_url/api/health"
}

printf 'Deploying %s after %s\n' "$revision" "$passing_run"
if ! compose_release "$revision" --build || ! check_health; then
  printf 'Release failed its deployment checks. Restoring %s.\n' "$previous" >&2
  sudo docker logs --tail 35 property-ledger-app-1 >&2 || true
  compose_release "$previous" --no-build
  check_health
  exit 1
fi
printf '%s\n' "$revision" > .deployed-revision.next
mv .deployed-revision.next .deployed-revision
printf '\nDeployed %s at %s\n' "$revision" "$app_url"
