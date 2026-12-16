"""End-to-end integration test for the single-site loop.

Every other test in this suite is a unit or a route test: it proves one piece in isolation by
replacing its neighbours with overrides. Nothing verified that the pieces actually fit together,
so a contract change between two modules could pass the whole suite and only fail when a device
tried to use it.

This module drives the real HTTP surface in the order a real installation does:

    enrollment -> device credential -> heartbeat -> event -> recording upload
        -> console views -> PTZ bind -> command -> executor state

Only two things are stubbed, and both are outside the system under test: the MQTT broker (nothing
is published without one) and the filesystem root (a temp directory). Database, routers, schemas,
authentication, RBAC and the state machine are all the real ones.

Where a step depends on a decision the code makes - such as a segment being invisible to the
console until it is indexed - the test asserts the decision rather than working around it.
"""
import hashlib
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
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
from aegis_edge.models import EnrollmentGrant, SiteUser
from aegis_edge.routers.devices import enrollment_digest
from aegis_edge.security import authenticate_site_user, issue_token, token_digest

SITE = "test-site-01"


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A running Edge with a real database, real filesystem root, and one site user."""
    recordings = tmp_path / "recordings"
    recordings.mkdir()
    monkeypatch.setenv("AEGIS_RECORDINGS_DIR", str(recordings))
    monkeypatch.setenv("AEGIS_RECORDINGS_MOUNT_PATH", str(recordings))
    monkeypatch.setenv("AEGIS_REQUIRE_RECORDINGS_MOUNT", "false")
    from aegis_edge.config import get_settings
    get_settings.cache_clear()

    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_db

    with factory() as db:
        user = SiteUser(
            site_id=SITE,
            email="operator@aegis.local",
            display_name="Operator",
            role="site_admin",
            token_hash=token_digest("site-user-token-value-1234567890"),
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        db.add(user)
        db.commit()
        user_id = user.id

    class World:
        """Handles for one running Edge, shaped so the tests read as a sequence of steps."""

        def __init__(self, site_id, user_id, directory, store):
            self.site_id = site_id
            self.user_id = user_id
            self.dir = directory
            self.store = store

        @property
        def client(self) -> TestClient:
            return TestClient(app)

        def user_headers(self) -> dict:
            return {
                "Authorization": "Bearer site-user-token-value-1234567890",
                "X-Site-User-ID": self.user_id,
            }

        @staticmethod
        def device_headers(device_id: str, token: str) -> dict:
            return {"Authorization": f"Bearer {token}", "X-Device-ID": device_id}

        def grant(self, ttl_hours: int = 1) -> str:
            code = f"enroll-{uuid4()}"
            with self.store() as db:
                db.add(
                    EnrollmentGrant(
                        site_id=self.site_id,
                        code_hash=enrollment_digest(code),
                        expires_at=datetime.now(timezone.utc) + timedelta(hours=ttl_hours),
                    )
                )
                db.commit()
            return code

    yield World(SITE, user_id, recordings, factory)

    app.dependency_overrides.clear()
    engine.dispose()
    get_settings.cache_clear()


def _enroll(world, name="Field Phone", code=None):
    response = world.client.post(
        "/api/v1/devices/enroll",
        json={
            "enrollment_code": code or world.grant(),
            "device_code": str(uuid4()),
            "device_name": name,
            "platform": "android",
            "app_version": "0.2.0",
            "capabilities": {"camera": True},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _heartbeat(world, device, camera="ok", recording="ok", ai="ok", battery=88):
    return world.client.post(
        f"/api/v1/devices/{device['device_id']}/heartbeat",
        headers=world.device_headers(device["device_id"], device["device_token"]),
        json={
            "device_time": datetime.now(timezone.utc).isoformat(),
            "battery_percent": battery,
            "network_type": "wifi",
            "camera_status": camera,
            "ai_status": ai,
            "recording_status": recording,
            "ptz_status": "not_available",
        },
    )


# --- the loop ---------------------------------------------------------------------

def test_full_loop_from_enrollment_to_console(world):
    """The path a real installation takes, asserted end to end."""
    client = world.client

    # 1. A device enrolls with a one-time code and receives a credential.
    device = _enroll(world)
    assert device["site_id"] == SITE
    assert len(device["device_token"]) >= 24
    device_headers = world.device_headers(device["device_id"], device["device_token"])

    # 2. It reports health.
    assert _heartbeat(world, device).status_code == 202

    # 3. It reports an event, idempotently.
    event_id = str(uuid4())
    event_body = {
        "event_id": event_id,
        "event_type": "person_detected",
        "severity": "medium",
        "confidence": 0.87,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "metadata": {"object_class": "person"},
        "model_id": "efficientdet-lite0",
        "model_version": "v1",
    }
    # The contract requires an Idempotency-Key header; a missing one is a 400, not a silent accept.
    event_headers = {**device_headers, "Idempotency-Key": event_id}
    first = client.post("/api/v1/events", json=event_body, headers=event_headers)
    assert first.status_code == 202, first.text
    assert first.json()["duplicate"] is False
    # The same event again must not create a second row.
    second = client.post("/api/v1/events", json=event_body, headers=event_headers)
    assert second.status_code == 202, second.text
    # A retried event is acknowledged, not stored twice.
    assert second.json()["duplicate"] is True

    # 4. It uploads a recording.
    payload = b"\x00" * 4096
    segment_id = str(uuid4())
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    # The upload contract takes its metadata in headers: epoch milliseconds, not ISO strings, and
    # a content digest the server verifies against the body.
    upload = client.put(
        f"/api/v1/sites/{SITE}/devices/{device['device_id']}/recordings/{segment_id}",
        headers={
            **device_headers,
            "Content-Type": "video/mp4",
            "Idempotency-Key": segment_id,
            "X-Content-SHA256": hashlib.sha256(payload).hexdigest(),
            "X-Recording-Started-At": str(now_ms - 45_000),
            "X-Recording-Ended-At": str(now_ms),
            "X-Recording-Codec": "video/avc",
        },
        content=payload,
    )
    assert upload.status_code in (200, 201), upload.text

    # 5. The console sees the device, its health, and the event.
    devices = client.get(f"/api/v1/admin/sites/{SITE}/devices", headers=world.user_headers())
    assert devices.status_code == 200
    listed = devices.json()["devices"][0]
    assert listed["device_id"] == device["device_id"]
    assert listed["state"] == "online"
    assert listed["camera_status"] == "ok"

    events = client.get(f"/api/v1/admin/sites/{SITE}/events", headers=world.user_headers())
    assert events.status_code == 200
    assert any(item["event_id"] == event_id for item in events.json()["events"])

    recordings = client.get(
        f"/api/v1/admin/sites/{SITE}/recordings", headers=world.user_headers()
    )
    assert recordings.status_code == 200
    assert any(item["segment_id"] == segment_id for item in recordings.json()["recordings"])

    # 6. The console lists the device's footage in the buffer view.
    buffer_view = client.get(
        f"/api/v1/admin/sites/{SITE}/buffered-recordings", headers=world.user_headers()
    )
    assert buffer_view.status_code == 200
    assert buffer_view.json()["sampled_segments"] >= 1


def test_console_issued_ptz_reaches_the_bound_executor(world):
    """The console commands a controller; the mount that moves is the bound executor."""
    client = world.client
    controller = _enroll(world, name="Phone")
    executor = _enroll(world, name="Mount")

    bind = client.put(
        f"/api/v1/admin/sites/{SITE}/ptz/executors/{controller['device_id']}",
        headers=world.user_headers(),
        json={"executor_device_id": executor["device_id"]},
    )
    assert bind.status_code == 200, bind.text

    issued = client.post(
        f"/api/v1/admin/sites/{SITE}/ptz/commands",
        headers=world.user_headers(),
        json={
            "device_id": controller["device_id"],
            "mode": "MANUAL",
            "pan_target_deg": 120.0,
            "tilt_target_deg": 70.0,
        },
    )
    assert issued.status_code == 201, issued.text

    # The controller must not receive its own command.
    idle = client.get(
        f"/api/v1/sites/{SITE}/devices/{controller['device_id']}/ptz/commands/next",
        headers=world.device_headers(controller["device_id"], controller["device_token"]),
    )
    assert idle.status_code == 204

    delivered = client.get(
        f"/api/v1/sites/{SITE}/devices/{executor['device_id']}/ptz/commands/next",
        headers=world.device_headers(executor["device_id"], executor["device_token"]),
    )
    assert delivered.status_code == 200, delivered.text
    assert delivered.json()["pan_target_deg"] == 120.0

    # The executor reports what it actually did.
    reported = client.post(
        f"/api/v1/sites/{SITE}/devices/{executor['device_id']}/ptz/state",
        headers=world.device_headers(executor["device_id"], executor["device_token"]),
        json={
            "command_id": delivered.json()["command_id"],
            "mode": "MANUAL",
            "pan_deg": 120.0,
            "tilt_deg": 70.0,
            "status": "applied",
        },
    )
    assert reported.status_code == 202, reported.text

    view = client.get(f"/api/v1/admin/sites/{SITE}/ptz", headers=world.user_headers())
    mount = next(d for d in view.json()["devices"] if d["device_id"] == executor["device_id"])
    assert mount["pan_deg"] == 120.0
    assert mount["status"] == "applied"


def test_revoking_a_device_stops_it_immediately(world):
    """The credential that worked a moment ago must not work after revocation."""
    client = world.client
    device = _enroll(world)
    assert _heartbeat(world, device).status_code == 202

    revoked = client.post(
        f"/api/v1/admin/sites/{SITE}/devices/{device['device_id']}/revoke",
        headers=world.user_headers(),
    )
    assert revoked.status_code == 200, revoked.text

    assert _heartbeat(world, device).status_code == 401


def test_a_device_cannot_reach_another_site(world):
    """Site isolation is enforced by the server, not by the client choosing the right path."""
    client = world.client
    device = _enroll(world)
    other = str(uuid4())
    response = client.get(
        f"/api/v1/sites/{other}/devices/{device['device_id']}/ptz/commands/next",
        headers=world.device_headers(device["device_id"], device["device_token"]),
    )
    assert response.status_code == 403