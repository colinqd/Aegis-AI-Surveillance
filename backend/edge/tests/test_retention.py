import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.db import Base
from aegis_edge.models import Event, EventRecordingSegment, RecordingLegalHold, RecordingSegment, RecordingRetentionAudit
from aegis_edge.retention import execute_retention, recover_pending, retention_preview


def _database():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def _segment(db, root, *, protected=False, status="READY", retention_until=None):
    now = datetime.now(timezone.utc)
    segment_id = str(uuid4())
    relative = f"site/device/{segment_id}.mp4"
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"recording-bytes")
    segment = RecordingSegment(
        id=segment_id, site_id=str(uuid4()), device_id=str(uuid4()),
        started_at=now - timedelta(days=40), ended_at=now - timedelta(days=40) + timedelta(seconds=45),
        relative_path=relative, size_bytes=len(b"recording-bytes"), sha256="a" * 64,
        codec="video/avc", status=status, protected=protected,
        retention_until=retention_until or now - timedelta(days=1),
    )
    db.add(segment)
    db.commit()
    return segment, path


def test_retention_defaults_to_preview_and_moves_to_trash_before_purge(tmp_path):
    engine, factory = _database()
    now = datetime.now(timezone.utc)
    try:
        with factory() as db:
            segment, source = _segment(db, tmp_path)
            preview = retention_preview(db, tmp_path, now)
            assert preview["candidate_count"] == 1
            assert source.exists()

            result = execute_retention(db, tmp_path, now, grace_days=7)
            assert result == {"recovered": 0, "moved_to_trash": 1, "purged": 0}
            assert not source.exists()
            assert segment.status == "TRASHED"
            trash = tmp_path / segment.trashed_path
            assert trash.is_file()
            assert db.query(RecordingRetentionAudit).filter_by(segment_id=segment.id).count() == 1

            purged = execute_retention(db, tmp_path, now + timedelta(days=8), grace_days=7)
            assert purged["purged"] == 1
            assert segment.status == "DELETED"
            assert not trash.exists()
            assert db.query(RecordingRetentionAudit).filter_by(action="PURGED").count() == 1
    finally:
        engine.dispose()


def test_protected_recordings_are_never_retention_candidates(tmp_path):
    engine, factory = _database()
    try:
        with factory() as db:
            segment, source = _segment(db, tmp_path, protected=True)
            preview = retention_preview(db, tmp_path, datetime.now(timezone.utc))
            assert preview["candidate_count"] == 0
            result = execute_retention(db, tmp_path, datetime.now(timezone.utc), grace_days=7)
            assert result["moved_to_trash"] == 0
            assert source.exists()
            assert segment.status == "READY"
    finally:
        engine.dispose()


def test_recovery_finishes_interrupted_delete_pending_move(tmp_path):
    engine, factory = _database()
    now = datetime.now(timezone.utc)
    try:
        with factory() as db:
            segment, source = _segment(db, tmp_path)
            trash_rel = f".trash/{segment.id}.{segment.sha256}.mp4"
            trash = tmp_path / trash_rel
            trash.parent.mkdir(parents=True, exist_ok=True)
            source.replace(trash)
            segment.status = "DELETE_PENDING"
            segment.trashed_path = trash_rel
            db.commit()

            assert recover_pending(db, tmp_path, now) == 1
            assert segment.status == "TRASHED"
            assert segment.trashed_at is not None
            assert trash.exists()
            assert not source.exists()
    finally:
        engine.dispose()


def test_retention_rejects_path_traversal(tmp_path):
    engine, factory = _database()
    try:
        with factory() as db:
            segment, source = _segment(db, tmp_path)
            segment.relative_path = "../../outside.mp4"
            db.commit()
            try:
                retention_preview(db, tmp_path, datetime.now(timezone.utc))
                assert False, "expected path traversal rejection"
            except ValueError as exc:
                assert str(exc) == "recording_path_outside_storage_root"
    finally:
        engine.dispose()


def test_event_link_does_not_create_indefinite_retention_block(tmp_path):
    engine, factory = _database()
    now = datetime.now(timezone.utc)
    try:
        with factory() as db:
            segment, source = _segment(db, tmp_path)
            event_id = str(uuid4())
            db.add(Event(
                id=event_id, site_id=segment.site_id, device_id=segment.device_id,
                idempotency_key=str(uuid4()), event_type="person_detected",
                severity="high", confidence=0.95,
                started_at=segment.started_at, ended_at=segment.ended_at,
                metadata_json={},
            ))
            db.add(EventRecordingSegment(event_id=event_id, segment_id=segment.id))
            segment.protected = False
            db.commit()

            assert retention_preview(db, tmp_path, now)["candidate_count"] == 1
            result = execute_retention(db, tmp_path, now, grace_days=7)
            assert result["moved_to_trash"] == 1
            assert not source.exists()
            assert segment.status == "TRASHED"
    finally:
        engine.dispose()



def test_active_legal_hold_blocks_trash_and_release_requires_audited_reason(tmp_path):
    from aegis_edge.legal_hold import place_hold, release_hold

    engine, factory = _database()
    now = datetime.now(timezone.utc)
    try:
        with factory() as db:
            segment, source = _segment(db, tmp_path)
            hold = place_hold(db, segment_id=segment.id, actor="operator-a", reason="incident review")
            assert retention_preview(db, tmp_path, now)["candidate_count"] == 0
            assert execute_retention(db, tmp_path, now, grace_days=7)["moved_to_trash"] == 0
            assert source.exists()
            try:
                release_hold(db, hold_id=hold.id, actor="operator-b", reason=" ")
                assert False, "empty release reason must fail"
            except ValueError as exc:
                assert str(exc) == "actor_and_release_reason_required"
            released = release_hold(db, hold_id=hold.id, actor="operator-b", reason="investigation closed")
            assert released.released_at is not None
            assert released.released_by == "operator-b"
            assert released.release_reason == "investigation closed"
            actions = [row.action for row in db.query(RecordingRetentionAudit).filter_by(segment_id=segment.id).all()]
            assert "LEGAL_HOLD_PLACED" in actions
            assert "LEGAL_HOLD_RELEASED" in actions
    finally:
        engine.dispose()


def test_event_link_does_not_create_a_legal_hold_without_explicit_hold(tmp_path):
    engine, factory = _database()
    now = datetime.now(timezone.utc)
    try:
        with factory() as db:
            segment, source = _segment(db, tmp_path)
            db.add(Event(
                id=str(uuid4()), site_id=segment.site_id, device_id=segment.device_id,
                idempotency_key=str(uuid4()), event_type="person_detected", severity="high",
                confidence=0.95, started_at=now, ended_at=now, metadata_json={},
            ))
            db.commit()
            assert retention_preview(db, tmp_path, now)["candidate_count"] == 1
    finally:
        engine.dispose()
