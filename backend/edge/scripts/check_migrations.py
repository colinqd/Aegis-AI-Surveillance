#!/usr/bin/env python3
"""Verify the deployed PostgreSQL Alembic revision set matches repository heads."""
from __future__ import annotations
import sys
from pathlib import Path
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine
from aegis_edge.config import get_settings

def main() -> int:
    edge_root = Path(__file__).resolve().parents[1]
    config = Config(str(edge_root / "alembic.ini"))
    config.set_main_option("script_location", str(edge_root / "migrations"))
    scripts = ScriptDirectory.from_config(config)
    expected = set(scripts.get_heads())
    if not expected:
        print("ERROR: repository contains no Alembic heads", file=sys.stderr)
        return 2
    engine = create_engine(get_settings().database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            current = set(MigrationContext.configure(connection).get_current_heads())
    finally:
        engine.dispose()
    if current != expected:
        print("MIGRATION DRIFT")
        print(f"Expected heads: {', '.join(sorted(expected))}")
        print(f"Database heads: {', '.join(sorted(current)) or '(none)'}")
        print("Apply reviewed migrations with deploy/nas/db-migrations.sh upgrade")
        return 1
    print(f"PASS: database revisions match repository heads ({', '.join(sorted(current))})")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
