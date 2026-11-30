#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
EDGE_DIR="$REPO_ROOT/backend/edge"
PYTHON="${AEGIS_PYTHON:-python3}"
MODE="${1:-check}"
EDGE_CONTAINER="${AEGIS_EDGE_CONTAINER:-}"

# Load the private deployment file when present. Existing exported operator
# variables take precedence over values in .env.
if [[ -f "$SCRIPT_DIR/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "$SCRIPT_DIR/.env"
  set +a
  EDGE_CONTAINER="${AEGIS_EDGE_CONTAINER:-$EDGE_CONTAINER}"
fi

[[ -d "$EDGE_DIR/migrations" && -f "$EDGE_DIR/alembic.ini" ]] || {
  echo "Edge API migration files were not found at $EDGE_DIR." >&2
  exit 2
}

run_edge_python() {
  if [[ -n "$EDGE_CONTAINER" ]]; then
    command -v docker >/dev/null 2>&1 || { echo "Docker CLI is required for container migration commands." >&2; exit 2; }
    RUNNING="$(docker inspect -f '{{.State.Running}}' "$EDGE_CONTAINER" 2>/dev/null || true)"
    [[ "$RUNNING" == "true" ]] || { echo "Edge API container is not running: $EDGE_CONTAINER" >&2; exit 2; }
    docker exec "$EDGE_CONTAINER" python "$@"
  else
    (cd "$EDGE_DIR" && "$PYTHON" "$@")
  fi
}

run_edge_alembic() {
  if [[ -n "$EDGE_CONTAINER" ]]; then
    command -v docker >/dev/null 2>&1 || { echo "Docker CLI is required for container migration commands." >&2; exit 2; }
    RUNNING="$(docker inspect -f '{{.State.Running}}' "$EDGE_CONTAINER" 2>/dev/null || true)"
    [[ "$RUNNING" == "true" ]] || { echo "Edge API container is not running: $EDGE_CONTAINER" >&2; exit 2; }
    docker exec "$EDGE_CONTAINER" python -m alembic -c /app/alembic.ini "$@"
  else
    (cd "$EDGE_DIR" && "$PYTHON" -m alembic -c alembic.ini "$@")
  fi
}

case "$MODE" in
  check)
    run_edge_python scripts/check_migrations.py
    ;;
  upgrade)
    [[ "${AEGIS_DEPLOYMENT_ENV:-}" == "staging" ]] || {
      echo "Refusing migration upgrade: set AEGIS_DEPLOYMENT_ENV=staging explicitly." >&2
      exit 2
    }
    [[ "${AEGIS_CONFIRM_MIGRATION_UPGRADE:-}" == "UPGRADE_STAGING_DATABASE" ]] || {
      echo "Refusing migration upgrade: set AEGIS_CONFIRM_MIGRATION_UPGRADE=UPGRADE_STAGING_DATABASE after backup verification." >&2
      exit 2
    }
    [[ "${AEGIS_BACKUP_VERIFIED:-}" == "true" ]] || {
      echo "Refusing migration upgrade: set AEGIS_BACKUP_VERIFIED=true only after the staging backup/restore check." >&2
      exit 2
    }
    run_edge_alembic upgrade head
    run_edge_python scripts/check_migrations.py
    ;;
  *)
    echo "Usage: $0 [check|upgrade]" >&2
    exit 2
    ;;
esac
