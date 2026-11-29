#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [[ ! -f .env ]]; then
  echo "Missing deploy/nas/.env. Copy .env.example to .env and edit it first." >&2
  exit 2
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

: "${AEGIS_HOSTNAME:?AEGIS_HOSTNAME is required}"
: "${ACME_EMAIL:?ACME_EMAIL is required}"
: "${AEGIS_EDGE_UPSTREAM:?AEGIS_EDGE_UPSTREAM is required}"

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker CLI is not installed." >&2
  exit 2
fi
docker info >/dev/null
docker compose version >/dev/null

NETWORK="${AEGIS_DOCKER_NETWORK:-aegis-net}"
if ! docker network inspect "$NETWORK" >/dev/null 2>&1; then
  echo "Docker network '$NETWORK' does not exist. Create/verify the private Edge network first." >&2
  exit 2
fi

if [[ "$AEGIS_HOSTNAME" == "console.example.net" || "$AEGIS_HOSTNAME" == *" "* ]]; then
  echo "AEGIS_HOSTNAME still looks like a placeholder or invalid hostname." >&2
  exit 2
fi
if [[ "$AEGIS_EDGE_UPSTREAM" == "edge-api:8080" ]]; then
  echo "NOTE: confirm that 'edge-api:8080' resolves to the real Edge API container on '$NETWORK'."
fi

docker compose --env-file .env config --quiet
echo "Preflight passed: Docker, Compose, external network, environment and Compose configuration are valid."
echo "This does not test Edge API health, TLS issuance, database migrations, recording mounts or user credentials."
