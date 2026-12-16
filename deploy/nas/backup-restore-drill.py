#!/usr/bin/env python3
"""Back up a staging PostgreSQL database and restore to a separate empty DB.

The restore target must end in _restore_drill. This tool never drops or cleans
the restore database. For a private NAS database, set AEGIS_POSTGRES_CONTAINER
so PostgreSQL client commands execute over the container's local socket.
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
    # Do not propagate connection URLs to child processes.
    for key in ("AEGIS_DATABASE_URL", "AEGIS_RESTORE_DATABASE_URL", "AEGIS_POSTGRES_PASSWORD", "AEGIS_TOKEN_PEPPER"):
        env.pop(key, None)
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


def _pg_executable(name: str) -> str:
    pg_bin = os.environ.get("AEGIS_PG_BIN", "").strip()
    if pg_bin:
        candidate = Path(pg_bin) / name
        if os.name == "nt" and candidate.with_suffix(".exe").is_file():
            candidate = candidate.with_suffix(".exe")
        return str(candidate)
    return name


def run_host(command: list[str], env: dict[str, str], *, capture: bool = False) -> str:
    command = [_pg_executable(command[0]), *command[1:]]
    result = subprocess.run(
        command, env=env, text=True, check=False,
        encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
    )
    if result.returncode:
        detail = (result.stderr or "").strip() if capture else ""
        fail(f"{Path(command[0]).name} failed with exit code {result.returncode}. {detail}")
    return result.stdout.strip() if capture else ""


def docker_environment() -> dict[str, str]:
    env = os.environ.copy()
    for key in ("AEGIS_DATABASE_URL", "AEGIS_RESTORE_DATABASE_URL", "AEGIS_POSTGRES_PASSWORD", "AEGIS_TOKEN_PEPPER", "PGPASSWORD"):
        env.pop(key, None)
    return env


def check_docker_container(container: str) -> None:
    if not shutil.which("docker"):
        fail("Docker CLI is required when AEGIS_POSTGRES_CONTAINER is set.")
    inspect = subprocess.run(
        ["docker", "inspect", "-f", "{{.State.Running}}", container],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        env=docker_environment(),
    )
    if inspect.returncode or inspect.stdout.strip() != "true":
        fail(f"PostgreSQL container is not running: {container}")


def scalar(sql: str, env: dict[str, str], container: str | None) -> str:
    if container:
        command = [
            "docker", "exec", container, "psql", "-X", "-A", "-t",
            "-v", "ON_ERROR_STOP=1", "-U", env["PGUSER"],
            "-d", env["PGDATABASE"], "-c", sql,
        ]
        result = subprocess.run(
            command, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            env=docker_environment(),
        )
        if result.returncode:
            fail(f"psql in PostgreSQL container failed: {result.stderr.strip()}")
        return result.stdout.strip()
    return run_host(
        [_pg_executable("psql"), "-X", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-c", sql],
        env, capture=True,
    )


def write_dump(dump_path: Path, source: dict[str, str], container: str | None) -> None:
    if container:
        command = [
            "docker", "exec", container, "pg_dump", "--format=custom",
            "--no-owner", "--no-acl", "--username", source["PGUSER"],
            "--dbname", source["PGDATABASE"],
        ]
    else:
        command = [
            _pg_executable("pg_dump"), "--format=custom", "--no-owner", "--no-acl",
            "--file", str(dump_path),
        ]
    if container:
        with dump_path.open("xb") as output_file:
            result = subprocess.run(
                command, stdout=output_file, stderr=subprocess.PIPE, check=False,
                env=docker_environment(),
            )
        if result.returncode:
            dump_path.unlink(missing_ok=True)
            fail(f"pg_dump in PostgreSQL container failed: {result.stderr.decode(errors='replace').strip()}")
    else:
        run_host(command, source)


def stage_dump_in_container(dump_path: Path, container: str) -> str:
    # pg_restore expects a filesystem path (it does not treat "-" as stdin).
    # Copy the archive via docker exec stdin to a mode-0600 temporary file.
    remote_path = f"/tmp/{dump_path.name}"
    with dump_path.open("rb") as input_file:
        result = subprocess.run(
            ["docker", "exec", "-i", container, "sh", "-c", 'umask 077; cat > "$1"', "sh", remote_path],
            stdin=input_file, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            env=docker_environment(),
        )
    if result.returncode:
        fail(f"Could not stage backup archive inside PostgreSQL container: {result.stderr.decode(errors='replace').strip()}")
    return remote_path


def inspect_dump(dump_path: Path, source: dict[str, str], container: str | None, remote_path: str | None) -> None:
    if container and remote_path:
        result = subprocess.run(
            ["docker", "exec", container, "pg_restore", "--list", remote_path],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            env=docker_environment(),
        )
        if result.returncode:
            fail(f"pg_restore --list in PostgreSQL container failed: {result.stderr.strip()}")
    else:
        run_host([_pg_executable("pg_restore"), "--list", str(dump_path)], source, capture=True)


def restore_dump(dump_path: Path, target: dict[str, str], container: str | None, remote_path: str | None) -> None:
    if container and remote_path:
        result = subprocess.run(
            [
                "docker", "exec", container, "pg_restore", "--exit-on-error",
                "--no-owner", "--no-acl", "--username", target["PGUSER"],
                "--dbname", target["PGDATABASE"], remote_path,
            ],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            env=docker_environment(),
        )
        if result.returncode:
            fail(f"pg_restore in PostgreSQL container failed: {result.stderr.strip()}")
    else:
        run_host([
            _pg_executable("pg_restore"), "--exit-on-error", "--no-owner", "--no-acl",
            "--dbname", target["PGDATABASE"], "--host", target["PGHOST"],
            "--port", target["PGPORT"], "--username", target["PGUSER"], str(dump_path),
        ], target)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    os.umask(0o077)
    source_url = os.environ.get("AEGIS_DATABASE_URL", "")
    target_url = os.environ.get("AEGIS_RESTORE_DATABASE_URL", "")
    if not source_url or not target_url:
        fail("Set AEGIS_DATABASE_URL and AEGIS_RESTORE_DATABASE_URL in the trusted operator environment.")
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

    container = os.environ.get("AEGIS_POSTGRES_CONTAINER", "").strip() or None
    if container:
        check_docker_container(container)
        if (source["PGHOST"], source["PGPORT"]) != (target["PGHOST"], target["PGPORT"]):
            fail("Container-mode restore requires source and target databases on the same PostgreSQL server.")
    else:
        pg_bin = os.environ.get("AEGIS_PG_BIN", "").strip()
        for binary in ("pg_dump", "pg_restore", "psql"):
            executable = _pg_executable(binary) if pg_bin else binary
            if pg_bin:
                if not Path(executable).is_file():
                    fail(f"Required PostgreSQL client command is missing: {executable}")
            elif not shutil.which(binary):
                fail(f"Required PostgreSQL client command is missing: {binary}")

    # The restore target must already exist and contain no user relations.
    # This command never creates, drops, or cleans the target database.
    table_count = int(scalar(
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname NOT IN ('pg_catalog','information_schema') "
        "AND c.relkind IN ('r','p','v','m','S','f')", target, container
    ) or "0")
    if table_count:
        fail(f"Restore target is not empty ({table_count} relations found); refusing to modify it.")

    revision_query = (
        "SELECT CASE WHEN to_regclass('public.alembic_version') IS NULL THEN 'none' "
        "ELSE coalesce((SELECT string_agg(version_num, ',' ORDER BY version_num) FROM alembic_version), 'none') END"
    )
    source_revision = scalar(revision_query, source, container)
    relation_query = (
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname NOT IN ('pg_catalog','information_schema') "
        "AND c.relkind IN ('r','p','v','m','S','f')"
    )
    source_relation_count = int(scalar(relation_query, source, container) or "0")
    backup_dir = Path(os.environ.get("AEGIS_BACKUP_DIR", "./aegis-backup-evidence")).expanduser().resolve()
    backup_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(backup_dir, 0o700)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    dump_path = backup_dir / f"aegis-staging-{timestamp}.dump"

    print("Starting PostgreSQL custom-format backup...")
    write_dump(dump_path, source, container)
    os.chmod(dump_path, 0o600)
    if dump_path.stat().st_size == 0:
        fail("Backup file is empty.")

    remote_dump_path = None
    try:
        if container:
            remote_dump_path = stage_dump_in_container(dump_path, container)
        inspect_dump(dump_path, source, container, remote_dump_path)

        print("Restoring into the explicitly named empty staging database...")
        restore_dump(dump_path, target, container, remote_dump_path)
    finally:
        if container and remote_dump_path:
            subprocess.run(
                ["docker", "exec", container, "rm", "-f", "--", remote_dump_path],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
                env=docker_environment(),
            )

    target_revision = scalar(revision_query, target, container)
    target_table_count = int(scalar(relation_query, target, container) or "0")
    if source_revision != target_revision:
        fail(f"Restored Alembic revision mismatch: source={source_revision}, target={target_revision}")
    if source_relation_count != target_table_count:
        fail(f"Restored relation count mismatch: source={source_relation_count}, target={target_table_count}")

    digest = sha256_file(dump_path)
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
