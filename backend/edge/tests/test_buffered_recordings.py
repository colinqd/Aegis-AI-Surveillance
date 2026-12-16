import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.db import Base, get_db
from aegis_edge.main import app
from aegis_edge.models import Event, RecordingSegment
from aegis_edge.security import authenticate_site_user


def _segment(site_id: str, device_id: str, started: datetime, size: int = 1024) -> RecordingSegment:
    return RecordingSegment(
        id=str(uuid4()), site_id=site_id, device_id=device_id,
        relative_path=f"{uuid4()}.mp4",
        started_at=started, ended_at=started + timedelta(seconds=45),
        size_bytes=size, sha256="a" * 64, codec="video/avc", status="READY",
        protected=False,
    )


@pytest.fixture
def stack():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    site_id, device_id = str(uuid4()), str(uuid4())
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[authenticate_site_user] = lambda: SimpleNamespace(
        id=str(uuid4()), site_id=site_id, role="viewer"
    )
    yield TestClient(app), factory, site_id, device_id
    app.dependency_overrides.clear()
    engine.dispose()


def test_footage_near_an_event_is_reported_as_protected(stack):
    client, factory, site_id, device_id = stack
    now = datetime.now(timezone.utc)
    with factory() as db:
        # One segment sits on top of the event, one is far away from it.
        db.add(_segment(site_id, device_id, now - timedelta(minutes=5), size=5000))
        db.add(_segment(site_id, device_id, now - timedelta(hours=3), size=7000))
        db.add(Event(
            id=str(uuid4()), site_id=site_id, device_id=device_id,
            idempotency_key=str(uuid4()), event_type="person_detected",
            severity="medium", started_at=now - timedelta(minutes=5),
            metadata={},
        ))
        db.commit()

    body = client.get(f"/api/v1/admin/sites/{site_id}/buffered-recordings").json()

    assert body["sampled_segments"] == 2
    assert body["protected"]["count"] == 1
    assert body["protected"]["bytes"] == 5000
    assert body["ordinary"]["count"] == 1
    assert body["ordinary"]["bytes"] == 7000


def test_no_events_means_everything_is_ordinary(stack):
    client, factory, site_id, device_id = stack
    now = datetime.now(timezone.utc)
    with factory() as db:
        db.add(_segment(site_id, device_id, now - timedelta(minutes=1)))
        db.commit()

    body = client.get(f"/api/v1/admin/sites/{site_id}/buffered-recordings").json()
    assert body["protected"]["count"] == 0
    assert body["ordinary"]["count"] == 1


def test_an_explicitly_protected_segment_counts_even_without_an_event(stack):
    client, factory, site_id, device_id = stack
    now = datetime.now(timezone.utc)
    with factory() as db:
        segment = _segment(site_id, device_id, now - timedelta(hours=2))
        segment.protected = True
        db.add(segment)
        db.commit()

    body = client.get(f"/api/v1/admin/sites/{site_id}/buffered-recordings").json()
    assert body["protected"]["count"] == 1
    assert body["ordinary"]["count"] == 0


def test_another_site_sees_nothing(stack):
    client, factory, site_id, device_id = stack
    now = datetime.now(timezone.utc)
    with factory() as db:
        db.add(_segment(site_id, device_id, now))
        db.commit()

    foreign = str(uuid4())
    assert client.get(f"/api/v1/admin/sites/{foreign}/buffered-recordings").status_code == 403
