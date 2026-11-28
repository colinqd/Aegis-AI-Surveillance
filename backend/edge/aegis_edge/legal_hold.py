"""Operator-managed recording legal holds with mandatory release reasons."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis_edge.db import SessionLocal
from aegis_edge.models import RecordingLegalHold, RecordingRetentionAudit, RecordingSegment


def place_hold(db: Session, *, segment_id: str, actor: str, reason: str) -> RecordingLegalHold:
    if not actor.strip() or len(actor) > 128 or not reason.strip():
        raise ValueError("actor_and_reason_required")
    segment = db.scalar(select(RecordingSegment).where(
        RecordingSegment.id == segment_id
    ).with_for_update())
    if segment is None or segment.status in {"DELETE_PENDING", "DELETED", "MISSING"}:
        raise ValueError("recording_not_available_for_legal_hold")
    active = db.scalar(select(RecordingLegalHold).where(
        RecordingLegalHold.segment_id == segment_id,
        RecordingLegalHold.released_at.is_(None),
    ))
    if active:
        return active
    hold = RecordingLegalHold(
        segment_id=segment.id, site_id=segment.site_id, device_id=segment.device_id,
        reason=reason.strip(), placed_by=actor.strip(),
    )
    db.add(hold)
    db.add(RecordingRetentionAudit(
        segment_id=segment.id, site_id=segment.site_id, device_id=segment.device_id,
        action="LEGAL_HOLD_PLACED", original_path=segment.relative_path,
        details={"actor": actor.strip(), "reason": reason.strip()},
    ))
    db.commit()
    return hold


def release_hold(db: Session, *, hold_id: str, actor: str, reason: str) -> RecordingLegalHold:
    if not actor.strip() or len(actor) > 128 or not reason.strip():
        raise ValueError("actor_and_release_reason_required")
    hold = db.scalar(select(RecordingLegalHold).where(
        RecordingLegalHold.id == hold_id
    ).with_for_update())
    if hold is None:
        raise ValueError("legal_hold_not_found")
    if hold.released_at is not None:
        raise ValueError("legal_hold_already_released")
    hold.released_at = datetime.now(timezone.utc)
    hold.released_by = actor.strip()
    hold.release_reason = reason.strip()
    db.add(RecordingRetentionAudit(
        segment_id=hold.segment_id, site_id=hold.site_id, device_id=hold.device_id,
        action="LEGAL_HOLD_RELEASED",
        details={"hold_id": hold.id, "actor": actor.strip(), "reason": reason.strip()},
    ))
    db.commit()
    return hold


def main():
    parser = argparse.ArgumentParser(description="Place or release a recording legal hold")
    sub = parser.add_subparsers(dest="action", required=True)
    place = sub.add_parser("place")
    place.add_argument("--segment-id", required=True)
    place.add_argument("--actor", required=True)
    place.add_argument("--reason", required=True)
    release = sub.add_parser("release")
    release.add_argument("--hold-id", required=True)
    release.add_argument("--actor", required=True)
    release.add_argument("--reason", required=True)
    args = parser.parse_args()
    with SessionLocal() as db:
        if args.action == "place":
            hold = place_hold(db, segment_id=args.segment_id, actor=args.actor, reason=args.reason)
            print(f"legal hold active: {hold.id}")
        else:
            hold = release_hold(db, hold_id=args.hold_id, actor=args.actor, reason=args.reason)
            print(f"legal hold released: {hold.id}")


if __name__ == "__main__":
    main()
