#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [[ ! -f .env ]]; then
  echo "Missing deploy/nas/.env. Copy .env.example to .env and replace all placeholders." >&2
  exit 2
fi
chmod 600 .env

set -a
# shellcheck disable=SC1091
source .env
set +a

: "${AEGIS_HOSTNAME:?AEGIS_HOSTNAME is required}"
: "${ACME_EMAIL:?ACME_EMAIL is required}"
: "${AEGIS_EDGE_UPSTREAM:?AEGIS_EDGE_UPSTREAM is required}"
: "${AEGIS_POSTGRES_PASSWORD:?AEGIS_POSTGRES_PASSWORD is required}"
: "${AEGIS_TOKEN_PEPPER:?AEGIS_TOKEN_PEPPER is required}"
: "${AEGIS_RECORDINGS_HOST_PATH:?AEGIS_RECORDINGS_HOST_PATH is required}"

command -v docker >/dev/null 2>&1 || { echo "Docker CLI is not installed." >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 is required." >&2; exit 2; }
docker info >/dev/null
docker compose version >/dev/null

[[ "$AEGIS_HOSTNAME" != "console.example.net" && "$AEGIS_HOSTNAME" != *" "* ]] || {
  echo "AEGIS_HOSTNAME still looks like a placeholder or invalid hostname." >&2
  exit 2
}
[[ "$AEGIS_POSTGRES_PASSWORD" =~ ^[A-Fa-f0-9]{64}$ ]] || {
  echo "AEGIS_POSTGRES_PASSWORD must be 64 hexadecimal characters (generate with: openssl rand -hex 32)." >&2
  exit 2
}
[[ "$AEGIS_TOKEN_PEPPER" =~ ^[A-Fa-f0-9]{64,}$ ]] || {
  echo "AEGIS_TOKEN_PEPPER must be at least 64 hexadecimal characters (generate independently with: openssl rand -hex 32)." >&2
  exit 2
}
[[ "${AEGIS_DEPLOYMENT_ENV:-}" == "staging" ]] || {
  echo "This preflight is for staging only; set AEGIS_DEPLOYMENT_ENV=staging." >&2
  exit 2
}
[[ "${AEGIS_SOURCE_DATABASE_CLASS:-}" == "staging" ]] || {
  echo "Set AEGIS_SOURCE_DATABASE_CLASS=staging for this staging stack." >&2
  exit 2
}

if [[ "$AEGIS_HOSTNAME" == "localhost" || "$AEGIS_HOSTNAME" == "127.0.0.1" ]]; then
  echo "AEGIS_HOSTNAME must be a DNS name reachable by staging clients." >&2
  exit 2
fi

RECORDINGS_PATH="$(realpath -m "$AEGIS_RECORDINGS_HOST_PATH")"
if [[ ! -d "$RECORDINGS_PATH" ]]; then
  echo "Recording volume path does not exist: $RECORDINGS_PATH" >&2
  echo "Mount/prepare the dedicated NAS data volume before deployment; preflight will not create it." >&2
  exit 2
fi
if [[ ! -w "$RECORDINGS_PATH" ]]; then
  echo "Recording volume is not writable by the deploying operator: $RECORDINGS_PATH" >&2
  exit 2
fi

# Validate both Compose models before creating or changing any container.
docker compose --env-file .env -f docker-compose.edge.yml config --quiet
docker compose --env-file .env -f docker-compose.yml config --quiet

NETWORK="${AEGIS_DOCKER_NETWORK:-aegis-net}"
DB_NETWORK="${AEGIS_DB_DOCKER_NETWORK:-aegis-db}"
if docker network inspect "$NETWORK" >/dev/null 2>&1; then
  echo "PASS: Edge/Console proxy network '$NETWORK' already exists."
else
  echo "NOTE: Edge/Console proxy network '$NETWORK' will be created by docker-compose.edge.yml."
fi
if docker network inspect "$DB_NETWORK" >/dev/null 2>&1; then
  echo "NOTE: isolated database network '$DB_NETWORK' already exists; verify it belongs only to this staging stack."
else
  echo "NOTE: isolated internal database network '$DB_NETWORK' will be created by docker-compose.edge.yml."
fi

echo "PASS: Docker, Compose, required staging secrets, recording path and both Compose models are valid."
echo "Next: start PostgreSQL and Edge API with docker-compose.edge.yml; then run staging-preflight.sh."
echo "This does not test DNS, ACME issuance, live DB readiness, migrations, TLS, RBAC, backups or Android."
