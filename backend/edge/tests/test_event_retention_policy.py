import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.db import Base
from aegis_edge.models import (
    Event, EventRecordingSegment, RecordingSegment,
    SiteEventRetentionPolicyAudit,
)
from aegis_edge.retention_policy import (
    configure_policy, resolve_event_retention_days, event_retention_deadline,
    recompute_linked_retention,
)


def _db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, expire_on_commit=False)


def _event(site_id, event_type="fall_detected", severity="critical"):
    now = datetime.now(timezone.utc)
    return Event(
        id=str(uuid4()), site_id=site_id, device_id=str(uuid4()),
        idempotency_key=str(uuid4()), event_type=event_type, severity=severity,
        confidence=0.99, started_at=now, ended_at=now + timedelta(seconds=5),
        metadata_json={},
    )


def test_exact_event_policy_precedes_severity_wildcard_and_is_audited(monkeypatch):
    import aegis_edge.retention_policy as policy
    monkeypatch.setattr(policy, "get_settings", lambda: type("Settings", (), {"recording_retention_days": 30})())
    engine, factory = _db()
    site_id = str(uuid4())
    try:
        with factory() as db:
            event = _event(site_id)
            db.add(event)
            db.commit()
            configure_policy(db, site_id=site_id, event_type="*", severity="critical",
                             retention_days=180, actor="operator-a")
            assert resolve_event_retention_days(db, event) == 180
            configure_policy(db, site_id=site_id, event_type="fall_detected", severity="critical",
                             retention_days=365, actor="operator-b")
            assert resolve_event_retention_days(db, event) == 365
            assert event_retention_deadline(db, event) == event.started_at + timedelta(days=365)
            assert db.query(SiteEventRetentionPolicyAudit).count() == 2
    finally:
        engine.dispose()


def test_event_policy_falls_back_to_existing_global_retention(monkeypatch):
    import aegis_edge.retention_policy as policy
    monkeypatch.setattr(policy, "get_settings", lambda: type("Settings", (), {"recording_retention_days": 30})())
    engine, factory = _db()
    try:
        with factory() as db:
            event = _event(str(uuid4()))
            assert resolve_event_retention_days(db, event) == 30
    finally:
        engine.dispose()


def test_recompute_uses_global_and_all_linked_event_deadlines(monkeypatch):
    import aegis_edge.retention_policy as policy
    monkeypatch.setattr(policy, "get_settings", lambda: type("Settings", (), {"recording_retention_days": 30})())
    engine, factory = _db()
    site_id, device_id = str(uuid4()), str(uuid4())
    started = datetime(2026, 1, 1, tzinfo=timezone.utc)
    try:
        with factory() as db:
            matching = _event(site_id, event_type="person_detected", severity="medium")
            other = _event(site_id, event_type="vehicle_detected", severity="high")
            matching.started_at = started
            other.started_at = started
            segment = RecordingSegment(
                id=str(uuid4()), site_id=site_id, device_id=device_id,
                started_at=started, ended_at=started + timedelta(seconds=45),
                relative_path=f"{site_id}/{device_id}/{uuid4()}.mp4",
                size_bytes=100, sha256="a" * 64, codec="video/avc",
                status="READY", retention_until=started + timedelta(days=30),
            )
            db.add_all([matching, other, segment])
            db.flush()
            db.add_all([
                EventRecordingSegment(event_id=matching.id, segment_id=segment.id),
                EventRecordingSegment(event_id=other.id, segment_id=segment.id),
            ])
            db.commit()

            configure_policy(db, site_id=site_id, event_type="person_detected",
                             severity="medium", retention_days=90, actor="admin")
            result = recompute_linked_retention(
                db, site_id=site_id, event_type="person_detected", severity="medium"
            )
            assert result["segments_updated"] == 1
            assert db.get(RecordingSegment, segment.id).retention_until == started + timedelta(days=90)

            # Shortening the matching event must not erase the other linked event's protection.
            configure_policy(db, site_id=site_id, event_type="vehicle_detected",
                             severity="high", retention_days=180, actor="admin")
            configure_policy(db, site_id=site_id, event_type="person_detected",
                             severity="medium", retention_days=7, actor="admin")
            result = recompute_linked_retention(
                db, site_id=site_id, event_type="person_detected", severity="medium"
            )
            assert result["segments_updated"] == 1
            assert db.get(RecordingSegment, segment.id).retention_until == started + timedelta(days=180)
    finally:
        engine.dispose()


def test_wildcard_recompute_selects_real_events_of_that_severity(monkeypatch):
    import aegis_edge.retention_policy as policy
    monkeypatch.setattr(policy, "get_settings", lambda: type("Settings", (), {"recording_retention_days": 30})())
    engine, factory = _db()
    site_id, device_id = str(uuid4()), str(uuid4())
    started = datetime(2026, 1, 1, tzinfo=timezone.utc)
    try:
        with factory() as db:
            event = _event(site_id, event_type="person_detected", severity="medium")
            event.started_at = started
            segment = RecordingSegment(
                id=str(uuid4()), site_id=site_id, device_id=device_id,
                started_at=started, ended_at=started + timedelta(seconds=45),
                relative_path=f"{site_id}/{device_id}/wildcard.mp4",
                size_bytes=100, sha256="b" * 64, codec="video/avc",
                status="READY", retention_until=started + timedelta(days=30),
            )
            db.add_all([event, segment])
            db.flush()
            db.add(EventRecordingSegment(event_id=event.id, segment_id=segment.id))
            db.commit()
            configure_policy(db, site_id=site_id, event_type="*",
                             severity="medium", retention_days=120, actor="admin")
            result = recompute_linked_retention(
                db, site_id=site_id, event_type="*", severity="medium"
            )
            assert result["segments_selected"] == 1
            assert db.get(RecordingSegment, segment.id).retention_until == started + timedelta(days=120)
    finally:
        engine.dispose()


def test_policy_rejects_out_of_range_retention():
    engine, factory = _db()
    try:
        with factory() as db:
            try:
                configure_policy(db, site_id=str(uuid4()), event_type="fall_detected",
                                 severity="critical", retention_days=0, actor="operator")
                assert False, "invalid retention must fail"
            except ValueError as exc:
                assert str(exc) == "retention_days_must_be_between_1_and_3650"
    finally:
        engine.dispose()
