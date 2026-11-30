#!/usr/bin/env python3
"""Create a PostgreSQL custom-format backup and restore it to an empty staging DB.

The restore target must be a separate database whose name ends with
_restore_drill. This command never drops or cleans the target database.
"""
from __future__ import annotations
import hashlib
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

CONFIRM = "RESTORE_TO_EMPTY_STAGING_DATABASE"

def fail(message: str) -> "NoReturn":
    raise SystemExit(f"FAIL: {message}")

def pg_environment(raw_url: str) -> dict[str, str]:
    parsed = urlsplit(raw_url)
    if parsed.scheme.split("+", 1)[0] not in {"postgres", "postgresql"}:
        fail("Database URLs must use postgres:// or postgresql://.")
    if not parsed.hostname or not parsed.path.strip("/"):
        fail("Database URL must include host and database name.")
    env = os.environ.copy()
    env.pop("AEGIS_DATABASE_URL", None)
    env.pop("AEGIS_RESTORE_DATABASE_URL", None)
    env.update({
        "PGHOST": parsed.hostname,
        "PGPORT": str(parsed.port or 5432),
        "PGUSER": unquote(parsed.username or ""),
        "PGPASSWORD": unquote(parsed.password or ""),
        "PGDATABASE": unquote(parsed.path.lstrip("/").split("/", 1)[0]),
    })
    query = parse_qs(parsed.query)
    if query.get("sslmode"):
        env["PGSSLMODE"] = query["sslmode"][0]
    if query.get("sslrootcert"):
        env["PGSSLROOTCERT"] = query["sslrootcert"][0]
    return env

def run(command: list[str], env: dict[str, str], *, capture: bool = False) -> str:
    result = subprocess.run(
        command, env=env, text=True, check=False,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if result.returncode:
        detail = (result.stderr or "").strip() if capture else ""
        fail(f"{Path(command[0]).name} failed with exit code {result.returncode}. {detail}")
    return result.stdout.strip() if capture else ""

def scalar(sql: str, env: dict[str, str]) -> str:
    return run(["psql", "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-c", sql], env, capture=True)

def main() -> int:
    os.umask(0o077)
    source_url = os.environ.get("AEGIS_DATABASE_URL", "")
    target_url = os.environ.get("AEGIS_RESTORE_DATABASE_URL", "")
    if not source_url or not target_url:
        fail("Set AEGIS_DATABASE_URL and AEGIS_RESTORE_DATABASE_URL in the trusted operator environment.")
    if os.environ.get("AEGIS_DEPLOYMENT_ENV") != "staging" or os.environ.get("AEGIS_SOURCE_DATABASE_CLASS") != "staging":
        fail("Backup source must be explicitly classified as staging; set AEGIS_DEPLOYMENT_ENV=staging and AEGIS_SOURCE_DATABASE_CLASS=staging.")
    if os.environ.get("AEGIS_DEPLOYMENT_ENV") != "staging" or os.environ.get("AEGIS_SOURCE_DATABASE_CLASS") != "staging":
        fail("Backup source must be explicitly classified as staging; set AEGIS_DEPLOYMENT_ENV=staging and AEGIS_SOURCE_DATABASE_CLASS=staging.")
    if os.environ.get("AEGIS_RESTORE_TARGET_CLASS") != "isolated-staging":
        fail("Set AEGIS_RESTORE_TARGET_CLASS=isolated-staging only for a disposable isolated staging database.")
    if os.environ.get("AEGIS_RESTORE_CONFIRM") != CONFIRM:
        fail(f"Explicit confirmation required: AEGIS_RESTORE_CONFIRM={CONFIRM}")

    source = pg_environment(source_url)
    target = pg_environment(target_url)
    if source["PGDATABASE"] == target["PGDATABASE"] and source["PGHOST"] == target["PGHOST"] and source["PGPORT"] == target["PGPORT"]:
        fail("Restore database is identical to the source database.")
    if not target["PGDATABASE"].endswith("_restore_drill"):
        fail("Restore database name must end with _restore_drill.")
    for binary in ("pg_dump", "pg_restore", "psql"):
        if not shutil.which(binary):
            fail(f"Required PostgreSQL client command is missing: {binary}")

    # The target must be empty. Never use --clean or --create.
    table_count = int(scalar(
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname NOT IN ('pg_catalog','information_schema') "
        "AND c.relkind IN ('r','p','v','m','S','f')", target
    ) or "0")
    if table_count:
        fail(f"Restore target is not empty ({table_count} relations found); refusing to modify it.")

    source_revision = scalar(
        "SELECT coalesce(string_agg(version_num, ',' ORDER BY version_num), 'none') FROM alembic_version",
        source,
    )
    backup_dir = Path(os.environ.get("AEGIS_BACKUP_DIR", "./aegis-backup-evidence")).expanduser().resolve()
    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(backup_dir, 0o700)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    dump_path = backup_dir / f"aegis-staging-{timestamp}.dump"

    print("Starting PostgreSQL custom-format backup...")
    run(["pg_dump", "--format=custom", "--no-owner", "--no-acl", "--file", str(dump_path)], source)
    os.chmod(dump_path, 0o600)
    if dump_path.stat().st_size == 0:
        fail("Backup file is empty.")
    run(["pg_restore", "--list", str(dump_path)], source, capture=True)

    print("Restoring into the explicitly named empty staging database...")
    run([
        "pg_restore", "--exit-on-error", "--no-owner", "--no-acl",
        "--dbname", target["PGDATABASE"], "--host", target["PGHOST"],
        "--port", target["PGPORT"], "--username", target["PGUSER"], str(dump_path),
    ], target)

    target_revision = scalar(
        "SELECT coalesce(string_agg(version_num, ',' ORDER BY version_num), 'none') FROM alembic_version",
        target,
    )
    target_table_count = int(scalar(
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname NOT IN ('pg_catalog','information_schema') "
        "AND c.relkind IN ('r','p','v','m','S','f')", target
    ) or "0")
    if source_revision != target_revision:
        fail(f"Restored Alembic revision mismatch: source={source_revision}, target={target_revision}")
    if target_table_count == 0:
        fail("Restored database contains no user relations.")

    digest = hashlib.sha256(dump_path.read_bytes()).hexdigest()
    print("PASS: PostgreSQL backup and isolated staging restore completed.")
    print(f"Backup file: {dump_path}")
    print(f"Backup bytes: {dump_path.stat().st_size}")
    print(f"SHA-256: {digest}")
    print(f"Alembic revision(s): {source_revision}")
    print(f"Restored user relations: {target_table_count}")
    print("The dump contains site data; keep it encrypted and access-controlled. This drill does not back up recording media.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
