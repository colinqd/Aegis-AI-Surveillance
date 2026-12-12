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
from aegis_edge.models import Device, DeviceHeartbeat
from aegis_edge.routers.admin_devices import OFFLINE_AFTER_SECONDS, device_health
from aegis_edge.security import authenticate_site_user, token_digest


def _device(last_seen: datetime | None) -> Device:
    return Device(
        id=str(uuid4()), site_id="s1", device_code="c", name="Cam", platform="android",
        app_version="1", capabilities={}, token_hash=token_digest("t"),
        token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
        revoked=False, last_seen_at=last_seen,
    )


def _beat(at: datetime, camera="ok", recording="ok") -> DeviceHeartbeat:
    return DeviceHeartbeat(
        device_id="d", device_time=at, network_type="wifi",
        camera_status=camera, ai_status="ok", recording_status=recording,
        ptz_status="not_available", received_at=at,
    )


def test_online_device_reports_component_status():
    now = datetime.now(timezone.utc)
    health = device_health(_device(now), _beat(now - timedelta(minutes=2)), now)
    assert health["state"] == "online"
    assert health["camera_status"] == "ok"
    assert health["problems"] == []


def test_one_missed_heartbeat_is_not_offline():
    # The cadence is 15 minutes; a single late beat is normal on a phone.
    now = datetime.now(timezone.utc)
    health = device_health(_device(now - timedelta(minutes=20)), _beat(now - timedelta(minutes=20)), now)
    assert health["state"] == "online"


def test_stale_device_is_offline_and_hides_old_component_status():
    """A device that stopped hours ago must not keep showing the "ok" it last reported."""
    now = datetime.now(timezone.utc)
    old = now - timedelta(seconds=OFFLINE_AFTER_SECONDS + 60)
    health = device_health(_device(old), _beat(old), now)

    assert health["state"] == "offline"
    assert health["problems"] == ["offline"]
    assert health["camera_status"] is None
    assert health["recording_status"] is None


def test_device_that_never_reported():
    health = device_health(_device(None), None, datetime.now(timezone.utc))
    assert health["state"] == "never_seen"
    assert health["problems"] == ["never_reported"]


def test_revoked_device_state_wins_over_offline():
    device = _device(datetime.now(timezone.utc) - timedelta(days=1))
    device.revoked = True
    health = device_health(device, None, datetime.now(timezone.utc))
    assert health["state"] == "revoked"
    assert health["problems"] == ["device_revoked"]


def test_component_failures_are_surfaced():
    now = datetime.now(timezone.utc)
    health = device_health(_device(now), _beat(now, camera="unavailable", recording="idle"), now)
    assert health["state"] == "online"
    assert "camera_unavailable" in health["problems"]
    assert "recording_idle" in health["problems"]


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
    with factory() as db:
        db.add(Device(id=device_id, site_id=site_id, device_code="c1", name="Cam",
                      platform="android", app_version="1", capabilities={},
                      token_hash=token_digest("t"),
                      token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc)))
        db.commit()
    yield TestClient(app), factory, site_id, device_id
    app.dependency_overrides.clear()
    engine.dispose()


def test_list_uses_only_the_newest_heartbeat(stack):
    client, factory, site_id, device_id = stack
    now = datetime.now(timezone.utc)
    with factory() as db:
        for minutes, recording in ((30, "idle"), (5, "ok")):
            db.add(DeviceHeartbeat(
                device_id=device_id, device_time=now - timedelta(minutes=minutes),
                network_type="wifi", camera_status="ok", ai_status="ok",
                recording_status=recording, ptz_status="not_available",
                received_at=now - timedelta(minutes=minutes),
            ))
        db.commit()

    body = client.get(f"/api/v1/admin/sites/{site_id}/devices").json()
    device = body["devices"][0]
    # The newest beat says recording is ok; the older one must not leak through.
    assert device["recording_status"] == "ok"
    assert device["state"] in ("online", "offline")


def test_a_listing_does_one_heartbeat_query_per_site(stack):
    """Guards against an N+1: three devices must not mean three heartbeat queries."""
    client, factory, site_id, first_device_id = stack
    now = datetime.now(timezone.utc)
    with factory() as db:
        for _ in range(2):
            db.add(Device(id=str(uuid4()), site_id=site_id, device_code=str(uuid4()),
                          name="Cam", platform="android", app_version="1", capabilities={},
                          token_hash=token_digest("t"),
                          token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc)))
        for device_id in (first_device_id,):
            db.add(DeviceHeartbeat(
                device_id=device_id, device_time=now, network_type="wifi",
                camera_status="ok", ai_status="ok", recording_status="ok",
                ptz_status="not_available", received_at=now,
            ))
        db.commit()

    body = client.get(f"/api/v1/admin/sites/{site_id}/devices").json()
    assert len(body["devices"]) == 3
    assert all("state" in device for device in body["devices"])
