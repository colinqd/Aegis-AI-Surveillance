"""Read-only NAS integrity scanner and operator recovery manifest.

The scanner never adopts, overwrites, moves, or deletes files. --apply only
persists verification outcomes in PostgreSQL. Restore bytes from a trusted
NAS snapshot/backup to the exact indexed path, then run another verification.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis_edge.config import get_settings
from aegis_edge.db import SessionLocal
from aegis_edge.models import RecordingIntegrityCheck, RecordingSegment

CHUNK_SIZE = 1024 * 1024
INDEXED_STATUSES = ("READY", "PROTECTED", "TRASHED")


def _safe_path(root: Path, relative: str) -> Path:
    rel = Path(relative)
    if rel.is_absolute() or not rel.parts or ".." in rel.parts:
        raise ValueError("recording_path_outside_storage_root")
    root_resolved = root.resolve()
    lexical = root / rel
    current = lexical
    while current != root and root in current.parents:
        if current.is_symlink():
            raise ValueError("recording_path_contains_symlink")
        current = current.parent
    resolved = lexical.resolve(strict=False)
    if resolved == root_resolved or root_resolved not in resolved.parents:
        raise ValueError("recording_path_outside_storage_root")
    return resolved


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _inspect_file(path: Path, expected_size: int | None, expected_sha: str | None) -> dict:
    if not path.is_file():
        return {"outcome": "MISSING", "actual_size_bytes": None, "actual_sha256": None}
    try:
        actual_size = path.stat().st_size
        if expected_size is not None and actual_size != expected_size:
            return {
                "outcome": "SIZE_MISMATCH",
                "actual_size_bytes": actual_size,
                "actual_sha256": None,
            }
        actual_sha = _sha256(path)
        if expected_sha and actual_sha.lower() != expected_sha.lower():
            return {
                "outcome": "HASH_MISMATCH",
                "actual_size_bytes": actual_size,
                "actual_sha256": actual_sha,
            }
        return {
            "outcome": "OK",
            "actual_size_bytes": actual_size,
            "actual_sha256": actual_sha,
        }
    except OSError as exc:
        return {
            "outcome": "READ_ERROR",
            "actual_size_bytes": None,
            "actual_sha256": None,
            "details": {"error": type(exc).__name__},
        }


def scan_integrity(
    db: Session,
    root: Path,
    now: datetime | None = None,
    limit: int = 10000,
    persist: bool = False,
) -> dict:
    if not 1 <= limit <= 100000:
        raise ValueError("limit_must_be_between_1_and_100000")
    if not root.is_dir():
        raise FileNotFoundError(f"recordings_root_unavailable: {root}")
    checked_at = now or datetime.now(timezone.utc)
    run_id = str(uuid4())
    segments = db.scalars(
        select(RecordingSegment)
        .where(RecordingSegment.status.in_(INDEXED_STATUSES))
        .order_by(RecordingSegment.received_at)
        .limit(limit)
    ).all()

    known_paths: set[str] = set()
    results: list[dict] = []
    for segment in segments:
        relative = segment.trashed_path if segment.status == "TRASHED" else segment.relative_path
        relative = relative or segment.relative_path
        known_paths.add(relative)
        try:
            path = _safe_path(root, relative)
            result = _inspect_file(path, segment.size_bytes, segment.sha256)
        except ValueError as exc:
            result = {
                "outcome": "PATH_UNSAFE",
                "actual_size_bytes": None,
                "actual_sha256": None,
                "details": {"reason": str(exc)},
            }
        result.update({
            "segment_id": segment.id,
            "site_id": segment.site_id,
            "device_id": segment.device_id,
            "relative_path": relative,
            "expected_size_bytes": segment.size_bytes,
            "expected_sha256": segment.sha256,
        })
        results.append(result)
        if persist:
            segment.integrity_status = result["outcome"]
            segment.last_integrity_check_at = checked_at
            db.add(RecordingIntegrityCheck(
                run_id=run_id,
                segment_id=segment.id,
                site_id=segment.site_id,
                device_id=segment.device_id,
                relative_path=relative,
                outcome=result["outcome"],
                expected_size_bytes=segment.size_bytes,
                actual_size_bytes=result.get("actual_size_bytes"),
                expected_sha256=segment.sha256,
                actual_sha256=result.get("actual_sha256"),
                details=result.get("details", {}),
                checked_at=checked_at,
            ))

    orphan_files: list[dict] = []
    files_scanned = 0
    truncated = False
    for path in root.rglob("*.mp4"):
        if files_scanned >= limit:
            truncated = True
            break
        files_scanned += 1
        try:
            relative = path.relative_to(root).as_posix()
            if relative in known_paths:
                continue
            if path.is_symlink():
                orphan_files.append({"relative_path": relative, "outcome": "ORPHAN_SYMLINK"})
                continue
            if not path.is_file():
                continue
            orphan_files.append({
                "relative_path": relative,
                "outcome": "ORPHAN_TRASH" if relative.startswith(".trash/") else "ORPHAN_FILE",
                "size_bytes": path.stat().st_size,
            })
        except OSError as exc:
            orphan_files.append({
                "relative_path": str(path),
                "outcome": "ORPHAN_READ_ERROR",
                "details": {"error": type(exc).__name__},
            })

    if persist:
        for orphan in orphan_files:
            db.add(RecordingIntegrityCheck(
                run_id=run_id,
                segment_id=None,
                site_id=None,
                device_id=None,
                relative_path=orphan["relative_path"],
                outcome=orphan["outcome"],
                expected_size_bytes=None,
                actual_size_bytes=orphan.get("size_bytes"),
                expected_sha256=None,
                actual_sha256=None,
                details=orphan.get("details", {}),
                checked_at=checked_at,
            ))
        db.commit()

    counts: dict[str, int] = {}
    for item in results + orphan_files:
        counts[item["outcome"]] = counts.get(item["outcome"], 0) + 1
    return {
        "run_id": run_id,
        "mode": "recorded" if persist else "preview_only",
        "checked_at": checked_at.isoformat(),
        "indexed_segments_checked": len(results),
        "orphan_files_found": len(orphan_files),
        "filesystem_mp4_files_scanned": files_scanned,
        "truncated": truncated or len(segments) == limit,
        "counts": counts,
        "segments": results,
        "orphan_files": orphan_files,
        "recovery_policy": (
            "Restore missing/corrupt bytes from a trusted backup to the exact indexed path; "
            "verify SHA-256 and size before marking healthy. Orphan files require manual "
            "provenance review and are never auto-indexed."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Aegis NAS recording integrity scan")
    parser.add_argument("--apply", action="store_true", help="persist scan results; never changes recording files")
    parser.add_argument("--limit", type=int, default=10000)
    parser.add_argument("--manifest", type=Path, help="write JSON recovery manifest to this path")
    args = parser.parse_args()
    if not 1 <= args.limit <= 100000:
        raise SystemExit("--limit must be between 1 and 100000")
    settings = get_settings()
    root = Path(settings.recordings_dir)
    with SessionLocal() as db:
        report = scan_integrity(db, root, limit=args.limit, persist=args.apply)
    if args.manifest:
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.manifest.with_name(args.manifest.name + ".tmp")
        temporary.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(temporary, args.manifest)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
