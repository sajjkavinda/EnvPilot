#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
if [[ "${1:-}" == stop ]]; then
  docker compose -f compose.bitbucket.yaml down
  rm -f .local-secrets/bitbucket_token .local-secrets/portal_session
  rmdir .local-secrets 2>/dev/null || true
  exit 0
fi
read -r -p "Bitbucket workspace [1x2network]: " workspace
export BITBUCKET_WORKSPACE="${workspace:-1x2network}"
read -r -p "Target branch [use repository default]: " BITBUCKET_TARGET_BRANCH
export BITBUCKET_TARGET_BRANCH
read -r -p "Atlassian account email: " BITBUCKET_EMAIL
export BITBUCKET_EMAIL
read -r -s -p "Scoped Bitbucket API token: " token
printf '\n'
if [[ -z "$BITBUCKET_EMAIL" || -z "$token" ]]; then
  echo "Email and token are required."
  exit 1
fi
session="$(openssl rand -hex 32)"
umask 077
mkdir -p .local-secrets
chmod 700 .local-secrets
# Compose bind-mounts each file separately into the unprivileged backend.
# The private parent directory restricts access on the operator's machine.
save_secret() {
  local staged
  staged=$(mktemp ".local-secrets/tmp.XXXXXXXX")
  printf '%s' "$2" > "$staged"
  chmod 444 "$staged"
  mv -f "$staged" ".local-secrets/$1"
}
save_secret bitbucket_token "$token"
save_secret portal_session "$session"
unset token
if ! docker compose -f compose.bitbucket.yaml up --build -d --force-recreate --wait; then
  docker compose -f compose.bitbucket.yaml logs --tail=25 backend frontend >&2
  exit 1
fi
printf 'Open http://127.0.0.1:%s\nLocal access code: %s\n' "${PORTAL_PORT:-8182}" "$session"
