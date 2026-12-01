import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.db import Base
from aegis_edge.models import Event, SiteEventRetentionPolicyAudit
from aegis_edge.retention_policy import configure_policy, resolve_event_retention_days, event_retention_deadline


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
