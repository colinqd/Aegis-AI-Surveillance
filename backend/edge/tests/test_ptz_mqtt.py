import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge import mqtt_topics, ptz_transport
from aegis_edge.db import Base, get_db
from aegis_edge.main import app
from aegis_edge.models import Device, PtzExecutor
from aegis_edge.security import authenticate_device


class RecordingTransport:
    def __init__(self):
        self.commands = []
        self.states = []

    def publish_command(self, command):
        self.commands.append(command)

    def publish_state(self, state):
        self.states.append(state)


class ExplodingTransport:
    def publish_command(self, command):
        raise RuntimeError("broker down")

    def publish_state(self, state):
        raise RuntimeError("broker down")


@pytest.fixture
def stack():
    site_id, controller_id, executor_id = str(uuid4()), str(uuid4()), str(uuid4())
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
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=controller_id, site_id=site_id
    )
    with factory() as db:
        for device_id, name in ((controller_id, "Phone"), (executor_id, "Mount")):
            db.add(Device(id=device_id, site_id=site_id, device_code=name, name=name,
                          platform="linux", app_version="0.2.0", capabilities={},
                          token_hash=name.lower() * 32,
                          token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc)))
        db.add(PtzExecutor(controller_device_id=controller_id, site_id=site_id,
                           executor_device_id=executor_id))
        db.commit()

    yield TestClient(app), site_id, controller_id, executor_id
    app.dependency_overrides.clear()
    ptz_transport.set_transport(None)
    engine.dispose()


def test_topics_match_the_baseline_layout():
    assert mqtt_topics.ptz_command_topic("s1", "d1") == "aegis/v1/s1/d1/ptz/cmd"
    assert mqtt_topics.ptz_state_topic("s1", "d1") == "aegis/v1/s1/d1/ptz/state"
    # A custom prefix must still produce a well-formed topic.
    assert mqtt_topics.ptz_command_topic("s", "d", "custom") == "custom/s/d/ptz/cmd"


def test_command_and_state_are_mirrored(stack):
    client, site_id, controller_id, executor_id = stack
    recorder = RecordingTransport()
    ptz_transport.set_transport(recorder)

    issued = client.post(f"/api/v1/sites/{site_id}/devices/{controller_id}/ptz/commands", json={
        "command_id": str(uuid4()), "mode": "MANUAL",
        "pan_target_deg": 120.0, "tilt_target_deg": 70.0, "valid_for_ms": 800,
    })
    assert issued.status_code == 201, issued.text

    assert len(recorder.commands) == 1
    mirrored = recorder.commands[0]
    # The mirror must be addressed to the executor, not the controller that issued it.
    assert mirrored.device_id == executor_id
    payload = ptz_transport.command_payload(mirrored)
    assert payload["mode"] == "MANUAL"
    assert payload["pan_target_deg"] == 120.0
    assert payload["tilt_target_deg"] == 70.0
    assert payload["valid_for_ms"] == 800
    assert payload["command_id"] == mirrored.id
    assert "track_id" not in payload  # absent, not null, per the schema

    # The executor reports state, so switch identity to it.
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=executor_id, site_id=site_id
    )
    reported = client.post(f"/api/v1/sites/{site_id}/devices/{executor_id}/ptz/state", json={
        "command_id": mirrored.id, "mode": "MANUAL", "pan_deg": 120.0, "tilt_deg": 70.0,
        "status": "applied",
    })
    assert reported.status_code == 202

    assert len(recorder.states) == 1
    state = recorder.states[0]
    assert state.device_id == executor_id
    state_payload = ptz_transport.state_payload(state)
    assert state_payload["status"] == "applied"
    assert state_payload["pan_deg"] == 120.0
    assert json.loads(json.dumps(state_payload))  # serialisable


def test_home_command_carries_no_angles(stack):
    client, site_id, controller_id, _ = stack
    recorder = RecordingTransport()
    ptz_transport.set_transport(recorder)

    issued = client.post(f"/api/v1/sites/{site_id}/devices/{controller_id}/ptz/commands", json={
        "command_id": str(uuid4()), "mode": "HOME", "valid_for_ms": 800,
    })
    assert issued.status_code == 201
    payload = ptz_transport.command_payload(recorder.commands[0])
    # The schema requires angles only for TRACK and MANUAL.
    assert "pan_target_deg" not in payload
    assert "tilt_target_deg" not in payload


def test_duplicate_command_is_not_mirrored_twice(stack):
    client, site_id, controller_id, _ = stack
    recorder = RecordingTransport()
    ptz_transport.set_transport(recorder)
    command_id = str(uuid4())
    body = {"command_id": command_id, "mode": "STOP", "valid_for_ms": 800}

    assert client.post(f"/api/v1/sites/{site_id}/devices/{controller_id}/ptz/commands",
                       json=body).status_code == 201
    assert client.post(f"/api/v1/sites/{site_id}/devices/{controller_id}/ptz/commands",
                       json=body).status_code == 200
    assert len(recorder.commands) == 1


def test_broker_failure_never_fails_the_request(stack):
    client, site_id, controller_id, _ = stack
    ptz_transport.set_transport(ExplodingTransport())

    issued = client.post(f"/api/v1/sites/{site_id}/devices/{controller_id}/ptz/commands", json={
        "command_id": str(uuid4()), "mode": "HOME", "valid_for_ms": 800,
    })
    assert issued.status_code == 201, "a broker outage must not fail a committed command"


def test_noop_transport_when_no_broker_is_configured(monkeypatch):
    monkeypatch.delenv("AEGIS_MQTT_HOST", raising=False)
    transport = ptz_transport.configure_from_environment()
    assert isinstance(transport, ptz_transport.NullTransport)
    # Publishing through the no-op must be silent.
    transport.publish_command(SimpleNamespace())
