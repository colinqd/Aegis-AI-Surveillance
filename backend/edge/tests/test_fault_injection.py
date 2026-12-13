"""Fault-injection tests for the single-site loop.

Every existing test walks the happy path. These push the conditions a real install meets and that
nothing has ever exercised: retries, contradictory clocks, storage exhaustion, a database that
fails mid-upload, and a second request racing the first.

The point is not to prove the code is robust but to find where it is not. Each test states the
behaviour the system *should* have, so a failure means either the code or the expectation is wrong,
and both are worth knowing.
"""
import hashlib
import os
import tempfile
from datetime import datetime, timedelta, timezone
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.db import Base, get_db
from aegis_edge.main import app
from aegis_edge.models import Device, EnrollmentGrant, Event, RecordingSegment
from aegis_edge.routers.devices import enrollment_digest
from aegis_edge.security import authenticate_site_user, token_digest

SITE = "test-site-01"
USER_TOKEN = "site-user-token-value-1234567890"


@pytest.fixture
def world(tmp_path, monkeypatch):
    recordings = tmp_path / "recordings"
    recordings.mkdir()
    monkeypatch.setenv("AEGIS_RECORDINGS_DIR", str(recordings))
    monkeypatch.setenv("AEGIS_RECORDINGS_MOUNT_PATH", str(recordings))
    monkeypatch.setenv("AEGIS_REQUIRE_RECORDINGS_MOUNT", "false")
    from aegis_edge.config import get_settings
    get_settings.cache_clear()

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db

    from aegis_edge.models import SiteUser
    with factory() as db:
        user = SiteUser(site_id=SITE, email="op@aegis.local", display_name="Op",
                        role="site_admin", token_hash=token_digest(USER_TOKEN),
                        expires_at=datetime.now(timezone.utc) + timedelta(days=1))
        db.add(user)
        db.commit()

    class World:
        def __init__(self):
            self.site_id = SITE
            self.dir = recordings
            self.store = factory

        @property
        def client(self):
            return TestClient(app)

        def user_headers(self):
            return {"Authorization": f"Bearer {USER_TOKEN}",
                    "X-Site-User-ID": self._user_id()}

        def _user_id(self):
            with self.store() as db:
                return db.scalars(select(SiteUser)).first().id

        def enroll(self, name="Phone"):
            code = f"enroll-{uuid4()}"
            with self.store() as db:
                db.add(EnrollmentGrant(site_id=SITE, code_hash=enrollment_digest(code),
                                       expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
                db.commit()
            response = self.client.post("/api/v1/devices/enroll", json={
                "enrollment_code": code, "device_code": str(uuid4()), "device_name": name,
                "platform": "android", "app_version": "0.2.0", "capabilities": {},
            })
            assert response.status_code == 201, response.text
            return response.json()

        @staticmethod
        def device_headers(device):
            return {"Authorization": f"Bearer {device['device_token']}",
                    "X-Device-ID": device["device_id"]}

    yield World()
    app.dependency_overrides.clear()
    engine.dispose()
    get_settings.cache_clear()


def _upload(world, device, payload=b"\x00" * 2048, headers=None, segment_id=None):
    segment = segment_id or str(uuid4())
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    merged = {
        **world.device_headers(device),
        "Content-Type": "video/mp4",
        "Idempotency-Key": segment,
        "X-Content-SHA256": hashlib.sha256(payload).hexdigest(),
        "X-Recording-Started-At": str(now_ms - 45_000),
        "X-Recording-Ended-At": str(now_ms),
        "X-Recording-Codec": "video/avc",
    }
    if headers:
        merged.update(headers)
    return world.client.put(
        f"/api/v1/sites/{world.site_id}/devices/{device['device_id']}/recordings/{segment}",
        headers=merged, content=payload,
    )


# --- retries and duplicates -------------------------------------------------------

def test_a_retried_upload_is_acknowledged_not_stored_twice(world):
    """The device retries whenever a response is lost; the second attempt must not duplicate."""
    device = world.enroll()
    payload = b"\x00" * 2048
    segment = str(uuid4())

    first = _upload(world, device, payload, segment_id=segment)
    second = _upload(world, device, payload, segment_id=segment)

    assert first.status_code in (200, 201), first.text
    assert second.status_code in (200, 201, 409), second.text
    with world.store() as db:
        rows = db.scalars(select(RecordingSegment).where(RecordingSegment.id == segment)).all()
        assert len(rows) == 1, "a retry must not create a second segment"


def test_a_retried_event_is_not_duplicated(world):
    device = world.enroll()
    event_id = str(uuid4())
    body = {
        "event_id": event_id, "event_type": "person_detected", "severity": "medium",
        "confidence": 0.9, "started_at": datetime.now(timezone.utc).isoformat(),
        "metadata": {}, "model_id": "m", "model_version": "v1",
    }
    headers = {**world.device_headers(device), "Idempotency-Key": event_id}

    first = world.client.post("/api/v1/events", json=body, headers=headers)
    second = world.client.post("/api/v1/events", json=body, headers=headers)

    assert first.status_code == 202, first.text
    assert second.status_code == 202, second.text
    assert second.json()["duplicate"] is True
    with world.store() as db:
        assert len(db.scalars(select(Event).where(Event.id == event_id)).all()) == 1


def test_a_corrupted_payload_is_rejected_rather_than_stored(world):
    """A digest mismatch must not leave a segment that later fails integrity checks."""
    device = world.enroll()
    payload = b"\x00" * 2048
    response = _upload(
        world, device, payload,
        headers={"X-Content-SHA256": hashlib.sha256(b"different").hexdigest()},
    )
    assert response.status_code == 422, response.text
    assert "recording_digest_mismatch" in response.text


# --- contradictory clocks ---------------------------------------------------------

def test_an_upload_that_ends_before_it_starts_is_rejected(world):
    """A device with a wrong clock must not create a segment with a negative duration."""
    device = world.enroll()
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    response = _upload(world, device, headers={
        "X-Recording-Started-At": str(now_ms),
        "X-Recording-Ended-At": str(now_ms - 60_000),
    })
    assert response.status_code == 400, response.text
    assert "invalid_recording_time_range" in response.text


def test_an_event_ending_before_it_starts_is_rejected(world):
    device = world.enroll()
    now = datetime.now(timezone.utc)
    event_id = str(uuid4())
    response = world.client.post("/api/v1/events", json={
        "event_id": event_id, "event_type": "person_detected", "severity": "medium",
        "started_at": now.isoformat(), "ended_at": (now - timedelta(minutes=5)).isoformat(),
        "metadata": {},
    }, headers={**world.device_headers(device), "Idempotency-Key": event_id})
    assert response.status_code == 422, response.text


def test_a_far_future_timestamp_does_not_break_the_console(world):
    """Clock skew is common on devices without NTP; it must not corrupt a listing."""
    device = world.enroll()
    future = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
    response = world.client.post(f"/api/v1/devices/{device['device_id']}/heartbeat", json={
        "device_time": future, "network_type": "wifi", "camera_status": "ok",
        "ai_status": "ok", "recording_status": "ok", "ptz_status": "not_available",
    }, headers=world.device_headers(device))
    assert response.status_code == 202

    listing = world.client.get(f"/api/v1/admin/sites/{SITE}/devices", headers=world.user_headers())
    assert listing.status_code == 200


# --- storage exhaustion -----------------------------------------------------------

def test_an_oversized_recording_is_refused_without_writing_it(world):
    """The size limit must be enforced before the body is committed to the volume."""
    device = world.enroll()
    before = {p.name for p in world.dir.rglob("*") if p.is_file()}
    response = _upload(
        world, device, b"\x00" * 2048,
        headers={"Content-Length": str(10 * 1024 ** 3)},
    )
    assert response.status_code == 413, response.text
    after = {p.name for p in world.dir.rglob("*") if p.is_file()}
    assert after == before, "a refused upload must not leave a file behind"


def test_uploads_still_work_after_a_refused_one(world):
    """A rejected upload must not poison the endpoint or take a lock with it."""
    device = world.enroll()
    _upload(world, device, b"\x00" * 2048, headers={"X-Content-SHA256": "0" * 64})
    good = _upload(world, device, b"\x01" * 2048)
    assert good.status_code in (200, 201), good.text


# --- concurrency ------------------------------------------------------------------

def test_two_devices_uploading_the_same_segment_id_do_not_collide(world):
    """Segment ids are per device; two devices must be able to use the same string."""
    first, second = world.enroll("A"), world.enroll("B")
    shared_id = str(uuid4())
    a = _upload(world, first, b"\x00" * 1024, segment_id=shared_id)
    b = _upload(world, second, b"\x01" * 1024, segment_id=shared_id)
    # Whichever way the server resolves it, neither may crash with a 500.
    assert a.status_code < 500, a.text
    assert b.status_code < 500, b.text


def test_an_unauthenticated_upload_is_refused(world):
    device = world.enroll()
    response = world.client.put(
        f"/api/v1/sites/{SITE}/devices/{device['device_id']}/recordings/{uuid4()}",
        headers={"Content-Type": "video/mp4"}, content=b"\x00" * 16,
    )
    assert response.status_code == 401


def test_a_revoked_device_stops_uploading_immediately(world):
    device = world.enroll()
    assert _upload(world, device, b"\x00" * 1024).status_code in (200, 201)

    revoke = world.client.post(
        f"/api/v1/admin/sites/{SITE}/devices/{device['device_id']}/revoke",
        headers=world.user_headers(),
    )
    assert revoke.status_code == 200

    after = _upload(world, device, b"\x02" * 1024)
    assert after.status_code == 401, after.text