#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

[[ -f .env ]] || { echo "Missing deploy/nas/.env; copy .env.example and set staging values." >&2; exit 2; }
chmod 600 .env
set -a
# shellcheck disable=SC1091
source .env
set +a

: "${AEGIS_HOSTNAME:?AEGIS_HOSTNAME is required}"
: "${ACME_EMAIL:?ACME_EMAIL is required}"
: "${AEGIS_EDGE_UPSTREAM:?AEGIS_EDGE_UPSTREAM is required}"
: "${AEGIS_EDGE_CONTAINER:?Set the running Edge API container name}"
: "${AEGIS_POSTGRES_CONTAINER:?Set the running PostgreSQL container name}"
: "${AEGIS_RECORDINGS_HOST_PATH:?Set the host path mounted for recordings}"
: "${AEGIS_RECORDINGS_CONTAINER_PATH:=/var/lib/aegis}"

command -v docker >/dev/null 2>&1 || { echo "Docker CLI is required." >&2; exit 2; }
command -v python3 >/dev/null 2>&1 || { echo "python3 is required." >&2; exit 2; }
docker info >/dev/null
docker compose version >/dev/null
NETWORK="${AEGIS_DOCKER_NETWORK:-aegis-net}"
DB_NETWORK="${AEGIS_DB_DOCKER_NETWORK:-aegis-db}"

for CONTAINER in "$AEGIS_EDGE_CONTAINER" "$AEGIS_POSTGRES_CONTAINER"; do
  RUNNING="$(docker inspect -f '{{.State.Running}}' "$CONTAINER" 2>/dev/null || true)"
  [[ "$RUNNING" == "true" ]] || { echo "FAIL: container is not running: $CONTAINER" >&2; exit 1; }
done

EDGE_NETWORKS="$(docker inspect -f '{{json .NetworkSettings.Networks}}' "$AEGIS_EDGE_CONTAINER")"
POSTGRES_NETWORKS="$(docker inspect -f '{{json .NetworkSettings.Networks}}' "$AEGIS_POSTGRES_CONTAINER")"
python3 - "$EDGE_NETWORKS" "$POSTGRES_NETWORKS" "$NETWORK" "$DB_NETWORK" <<'PY'
import json, sys
edge_networks, db_networks = json.loads(sys.argv[1]), json.loads(sys.argv[2])
proxy, database = sys.argv[3], sys.argv[4]
if proxy not in edge_networks:
    raise SystemExit(f"FAIL: Edge API is not connected to proxy network {proxy}")
if database not in edge_networks:
    raise SystemExit(f"FAIL: Edge API is not connected to database network {database}")
if database not in db_networks:
    raise SystemExit(f"FAIL: PostgreSQL is not connected to isolated database network {database}")
if proxy in db_networks:
    raise SystemExit("FAIL: PostgreSQL must not be connected to the Edge/Console proxy network")
print(f"PASS: Edge API is on {proxy} and {database}; PostgreSQL is isolated on {database}")
PY

# Edge API and PostgreSQL must not publish host ports; only Caddy publishes 80/443.
for CONTAINER in "$AEGIS_EDGE_CONTAINER" "$AEGIS_POSTGRES_CONTAINER"; do
  PORTS="$(docker inspect -f '{{json .NetworkSettings.Ports}}' "$CONTAINER")"
  python3 - "$PORTS" "$CONTAINER" <<'PY'
import json, sys
ports, name = (json.loads(sys.argv[1] or "{}") or {}), sys.argv[2]
published = {port: mappings for port, mappings in ports.items() if mappings}
if published:
    raise SystemExit(f"FAIL: {name} publishes host ports: {published}")
print(f"PASS: {name} has no published host ports")
PY
done

docker exec "$AEGIS_POSTGRES_CONTAINER" sh -lc 'pg_isready' >/dev/null
echo "PASS: PostgreSQL accepts readiness checks"
docker exec "$AEGIS_EDGE_CONTAINER" python -c 'import urllib.request; r=urllib.request.urlopen("http://127.0.0.1:8080/healthz", timeout=5); assert r.status == 200'
echo "PASS: Edge API local health endpoint"

docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$AEGIS_EDGE_CONTAINER" |
python3 -c '
import sys
values = {}
for item in sys.stdin.read().splitlines():
    key, sep, value = item.partition("=")
    if sep:
        values[key] = value
if not values.get("AEGIS_DATABASE_URL"):
    raise SystemExit("FAIL: AEGIS_DATABASE_URL is not configured in the Edge API container")
if len(values.get("AEGIS_TOKEN_PEPPER", "")) < 32:
    raise SystemExit("FAIL: AEGIS_TOKEN_PEPPER is missing or shorter than 32 characters")
if values.get("AEGIS_RECORDING_DELETION_ENABLED", "false").lower() == "true":
    raise SystemExit("FAIL: recording deletion is enabled; staging preflight requires it to remain disabled")
if values.get("AEGIS_REQUIRE_RECORDINGS_MOUNT", "true").lower() != "true":
    raise SystemExit("FAIL: AEGIS_REQUIRE_RECORDINGS_MOUNT must remain true")
print("PASS: Edge API database/pepper configuration present; deletion remains disabled; mount guard enabled")
'

HOST_PATH="$(realpath -e "$AEGIS_RECORDINGS_HOST_PATH")"
[[ -d "$HOST_PATH" ]] || { echo "FAIL: recording host path is not a directory." >&2; exit 1; }
MOUNTS="$(docker inspect -f '{{json .Mounts}}' "$AEGIS_EDGE_CONTAINER")"
python3 - "$MOUNTS" "$HOST_PATH" "$AEGIS_RECORDINGS_CONTAINER_PATH" <<'PY'
import json, os, sys
mounts, source, destination = json.loads(sys.argv[1]), os.path.realpath(sys.argv[2]), sys.argv[3]
matches = [m for m in mounts if m.get("Destination") == destination]
if not matches:
    raise SystemExit(f"FAIL: Edge container has no mount at {destination}")
if matches[0].get("Type") != "bind":
    raise SystemExit("FAIL: recording volume must be a NAS bind mount, not the container writable layer")
if os.path.realpath(matches[0].get("Source", "")) != source:
    raise SystemExit("FAIL: recording mount source does not match AEGIS_RECORDINGS_HOST_PATH")
if not matches[0].get("RW", False):
    raise SystemExit("FAIL: recording mount is not read-write")
print(f"PASS: recording volume is mounted at {destination}")
PY
DB_MOUNTS="$(docker inspect -f '{{json .Mounts}}' "$AEGIS_POSTGRES_CONTAINER")"
python3 - "$DB_MOUNTS" "${AEGIS_POSTGRES_VOLUME:-aegis-postgres-data}" <<'PY'
import json, sys
mounts, expected = json.loads(sys.argv[1]), sys.argv[2]
matches = [m for m in mounts if m.get("Destination") == "/var/lib/postgresql/data"]
if len(matches) != 1:
    raise SystemExit("FAIL: PostgreSQL data directory is not backed by exactly one persistent volume")
mount = matches[0]
if mount.get("Type") != "volume" or mount.get("Name") != expected or not mount.get("RW", False):
    raise SystemExit(f"FAIL: PostgreSQL data mount must be writable named volume {expected}; got {mount}")
print(f"PASS: PostgreSQL data is persisted in named volume {expected}")
print(f"INFO: Docker volume host source: {mount.get('Source', '(unknown)')}")
PY
WRITE_PROBE="/var/lib/aegis/.aegis-write-probe-$"
docker exec --user 10001:10001 "$AEGIS_EDGE_CONTAINER" sh -c 'umask 077; printf probe > "$1"; rm -f "$1"' sh "$WRITE_PROBE"
echo "PASS: Edge API UID 10001 can create and remove a file on the recordings volume"
df -h "$HOST_PATH"
docker compose --env-file .env config --quiet

echo
echo "PASS: staging host preflight completed."
echo "Next: run db-migrations.sh check, tls-check.sh, and acceptance.sh once per role."
