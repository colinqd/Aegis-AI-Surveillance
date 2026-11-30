#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd)"
EDGE_DIR="$REPO_ROOT/backend/edge"
PYTHON="${AEGIS_PYTHON:-python3}"
MODE="${1:-check}"

[[ -d "$EDGE_DIR/migrations" && -f "$EDGE_DIR/alembic.ini" ]] || {
  echo "Edge API migration files were not found at $EDGE_DIR." >&2
  exit 2
}
case "$MODE" in
  check)
    cd "$EDGE_DIR"
    "$PYTHON" scripts/check_migrations.py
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
    [[ "${AEGIS_BACKUP_VERIFIED:-}" == "true" ]] || {
      echo "Refusing migration upgrade: set AEGIS_BACKUP_VERIFIED=true only after the staging backup/restore check." >&2
      exit 2
    }
    cd "$EDGE_DIR"
    "$PYTHON" -m alembic -c alembic.ini upgrade head
    "$PYTHON" scripts/check_migrations.py
    ;;
  *)
    echo "Usage: $0 [check|upgrade]" >&2
    exit 2
    ;;
esac
