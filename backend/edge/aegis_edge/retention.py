"""Operator-only NAS retention lifecycle.

Dry-run is the default. Physical moves require both --execute and an explicit
AEGIS_RECORDING_DELETION_ENABLED=true setting. Device HTTP tokens are not used.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from aegis_edge.config import get_settings
from aegis_edge.db import SessionLocal
from aegis_edge.models import RecordingLegalHold, RecordingRetentionAudit, RecordingSegment


def _safe_path(root: Path, relative: str) -> Path:
    candidate = (root / relative).resolve()
    resolved_root = root.resolve()
    if candidate == resolved_root or resolved_root not in candidate.parents:
        raise ValueError("recording_path_outside_storage_root")
    return candidate


def _audit(db: Session, segment: RecordingSegment, action: str,
           original: str | None = None, trash: str | None = None,
           details: dict | None = None) -> None:
    db.add(RecordingRetentionAudit(
        segment_id=segment.id, site_id=segment.site_id, device_id=segment.device_id,
        action=action, original_path=original, trash_path=trash, details=details or {},
    ))


def _is_after(value: datetime, reference: datetime) -> bool:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    return value > reference


def _active_legal_hold_exists():
    return exists(select(RecordingLegalHold.id).where(
        RecordingLegalHold.segment_id == RecordingSegment.id,
        RecordingLegalHold.released_at.is_(None),
    ))


def retention_preview(db: Session, root: Path, now: datetime, limit: int = 2000) -> dict:
    candidates = db.scalars(select(RecordingSegment).where(
        RecordingSegment.status == "READY",
        RecordingSegment.protected.is_(False),
        RecordingSegment.retention_until.is_not(None),
        RecordingSegment.retention_until <= now,
        ~_active_legal_hold_exists(),
    ).order_by(RecordingSegment.retention_until).limit(limit)).all()
    items = []
    for segment in candidates:
        path = _safe_path(root, segment.relative_path)
        items.append({
            "segment_id": segment.id, "site_id": segment.site_id,
            "size_bytes": segment.size_bytes, "file_exists": path.is_file(),
            "retention_until": segment.retention_until.isoformat(),
        })
    return {"mode": "preview_only", "candidate_count": len(items),
            "candidate_bytes": sum(item["size_bytes"] for item in items), "candidates": items}


def _move_to_trash(db: Session, segment: RecordingSegment, root: Path, now: datetime) -> str:
    source = _safe_path(root, segment.relative_path)
    trash_rel = str(Path(".trash") / f"{segment.id}.{segment.sha256}.mp4")
    destination = _safe_path(root, trash_rel)
    destination.parent.mkdir(parents=True, exist_ok=True)

    # Persist intent first. A restart can finish or reconcile this operation.
    segment.status = "DELETE_PENDING"
    segment.trashed_path = trash_rel
    db.commit()

    if source.exists() and not destination.exists():
        os.replace(source, destination)  # same-volume atomic rename
    elif source.exists() and destination.exists():
        raise RuntimeError("both_original_and_trash_exist")
    elif not destination.exists():
        segment.status = "MISSING"
        _audit(db, segment, "MISSING_BEFORE_RETENTION", segment.relative_path, trash_rel)
        db.commit()
        return ""

    segment.status = "TRASHED"
    segment.trashed_at = now
    _audit(db, segment, "MOVED_TO_TRASH", segment.relative_path, trash_rel)
    db.commit()
    return trash_rel


def recover_pending(db: Session, root: Path, now: datetime) -> int:
    pending = db.scalars(select(RecordingSegment).where(
        RecordingSegment.status == "DELETE_PENDING"
    )).all()
    recovered = 0
    for segment in pending:
        source = _safe_path(root, segment.relative_path)
        if not segment.trashed_path:
            segment.status = "READY"
            db.commit()
            continue
        destination = _safe_path(root, segment.trashed_path)
        if source.exists() and not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, destination)
        if destination.exists() and not source.exists():
            segment.status = "TRASHED"
            segment.trashed_at = segment.trashed_at or now
            _audit(db, segment, "RECOVERED_TRASH_MOVE", segment.relative_path, segment.trashed_path)
            db.commit()
            recovered += 1
        elif source.exists() and destination.exists():
            previous_trash_path = segment.trashed_path
            segment.status = "READY"
            segment.trashed_path = None
            _audit(db, segment, "RECOVERY_CONFLICT_RESTORED", segment.relative_path,
                   previous_trash_path, {"reason": "both_paths_exist"})
            db.commit()
        else:
            segment.status = "MISSING"
            _audit(db, segment, "MISSING_DURING_RECOVERY", segment.relative_path, segment.trashed_path)
            db.commit()
    return recovered


def purge_expired_trash(db: Session, root: Path, now: datetime, grace_days: int, limit: int = 2000) -> int:
    cutoff = now - timedelta(days=grace_days)
    trashed = db.scalars(select(RecordingSegment).where(
        RecordingSegment.status == "TRASHED",
        RecordingSegment.trashed_at.is_not(None),
        RecordingSegment.trashed_at <= cutoff,
        RecordingSegment.protected.is_(False),
        ~_active_legal_hold_exists(),
    ).order_by(RecordingSegment.trashed_at).limit(limit)).all()
    purged = 0
    for candidate in trashed:
        segment = db.scalar(select(RecordingSegment).where(
            RecordingSegment.id == candidate.id
        ).with_for_update())
        if segment is None or segment.status != "TRASHED" or segment.protected:
            continue
        if db.scalar(select(exists().where(
            RecordingLegalHold.segment_id == segment.id,
            RecordingLegalHold.released_at.is_(None),
        ))):
            continue
        if not segment.trashed_path:
            segment.status = "MISSING"
            _audit(db, segment, "MISSING_TRASH_PATH", segment.relative_path)
            db.commit()
            continue
        path = _safe_path(root, segment.trashed_path)
        if not path.is_file():
            segment.status = "MISSING"
            _audit(db, segment, "MISSING_TRASH_FILE", segment.relative_path, segment.trashed_path)
            db.commit()
            continue
        path.unlink()
        segment.status = "DELETED"
        segment.deleted_at = now
        _audit(db, segment, "PURGED", segment.relative_path, segment.trashed_path)
        db.commit()
        purged += 1
    return purged


def execute_retention(db: Session, root: Path, now: datetime, grace_days: int, limit: int = 2000) -> dict:
    recovered = recover_pending(db, root, now)
    candidates = db.scalars(select(RecordingSegment).where(
        RecordingSegment.status == "READY",
        RecordingSegment.protected.is_(False),
        RecordingSegment.retention_until.is_not(None),
        RecordingSegment.retention_until <= now,
        ~_active_legal_hold_exists(),
    ).order_by(RecordingSegment.retention_until).limit(limit)).all()
    moved = 0
    for candidate in candidates:
        # Serialize against event-link requests; the API also locks these rows.
        segment = db.scalar(select(RecordingSegment).where(
            RecordingSegment.id == candidate.id
        ).with_for_update())
        if (segment is None or segment.protected or segment.status != "READY"
                or segment.retention_until is None or _is_after(segment.retention_until, now)):
            continue
        has_hold = db.scalar(select(exists().where(
            RecordingLegalHold.segment_id == segment.id,
            RecordingLegalHold.released_at.is_(None),
        )))
        if has_hold:
            continue
        if _move_to_trash(db, segment, root, now):
            moved += 1
    purged = purge_expired_trash(db, root, now, grace_days, limit)
    return {"recovered": recovered, "moved_to_trash": moved, "purged": purged}


def main() -> None:
    parser = argparse.ArgumentParser(description="Aegis NAS recording retention operator")
    parser.add_argument("--execute", action="store_true", help="perform filesystem changes; default is dry-run")
    parser.add_argument("--limit", type=int, default=2000)
    args = parser.parse_args()
    settings = get_settings()
    if not 1 <= args.limit <= 10000:
        raise SystemExit("--limit must be between 1 and 10000")
    root = Path(settings.recordings_dir)
    if not root.is_dir():
        raise SystemExit(f"recordings directory unavailable: {root}")
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        if not args.execute:
            print(json.dumps(retention_preview(db, root, now, args.limit), indent=2))
            return
        if not settings.recording_deletion_enabled:
            raise SystemExit("refusing deletion: set AEGIS_RECORDING_DELETION_ENABLED=true explicitly")
        result = execute_retention(db, root, now, settings.recording_trash_grace_days, args.limit)
        print(json.dumps({"mode": "executed", **result}, indent=2))


if __name__ == "__main__":
    main()
