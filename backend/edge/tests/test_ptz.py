import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.main import app
from aegis_edge.db import Base, get_db
from aegis_edge.models import PtzCommand, PtzExecutor
from aegis_edge.security import authenticate_device


def _install_test_database():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    return engine, factory


def _bind(engine, site_id: str, device_id: str) -> None:
    """Controllers address themselves; Edge delivers to the bound executor."""
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(PtzExecutor(controller_device_id=device_id, site_id=site_id,
                           executor_device_id=device_id))
        db.commit()


def _command(command_id: str, **overrides) -> dict:
    payload = {
        "command_id": command_id,
        "mode": "TRACK",
        "track_id": "track-1",
        "pan_target_deg": 90.0,
        "tilt_target_deg": 90.0,
        "valid_for_ms": 500,
    }
    payload.update(overrides)
    return payload


def _base(site_id: str, device_id: str) -> str:
    return f"/api/v1/sites/{site_id}/devices/{device_id}/ptz"


def test_issue_deliver_and_report_roundtrip():
    site_id, device_id = str(uuid4()), str(uuid4())
    command_id = str(uuid4())
    engine, _ = _install_test_database()
    _bind(engine, site_id, device_id)
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with TestClient(app) as client:
            base = _base(site_id, device_id)

            issued = client.post(f"{base}/commands", json=_command(command_id))
            assert issued.status_code == 201, issued.text
            assert issued.json()["duplicate"] is False

            delivered = client.get(f"{base}/commands/next")
            assert delivered.status_code == 200, delivered.text
            body = delivered.json()
            assert body["command_id"] == command_id
            assert body["mode"] == "TRACK"
            assert body["pan_target_deg"] == 90.0
            assert body["valid_for_ms"] == 500

            # A command is consumed exactly once.
            assert client.get(f"{base}/commands/next").status_code == 204

            assert client.get(f"{base}/state").status_code == 404
            reported = client.post(
                f"{base}/state",
                json={
                    "command_id": command_id,
                    "mode": "TRACK",
                    "pan_deg": 91.5,
                    "tilt_deg": 88.0,
                    "status": "applied",
                },
            )
            assert reported.status_code == 202, reported.text
            state = client.get(f"{base}/state")
            assert state.status_code == 200
            assert state.json()["command_id"] == command_id
            assert state.json()["pan_deg"] == 91.5
            assert state.json()["status"] == "applied"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_duplicate_command_id_is_idempotent():
    site_id, device_id = str(uuid4()), str(uuid4())
    command_id = str(uuid4())
    engine, _ = _install_test_database()
    _bind(engine, site_id, device_id)
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with TestClient(app) as client:
            base = _base(site_id, device_id)
            first = client.post(f"{base}/commands", json=_command(command_id))
            second = client.post(f"{base}/commands", json=_command(command_id))
            assert first.status_code == 201
            assert second.status_code == 200
            assert second.json()["duplicate"] is True
            # The retry must not create a second deliverable command.
            assert client.get(f"{base}/commands/next").status_code == 200
            assert client.get(f"{base}/commands/next").status_code == 204
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_new_command_supersedes_pending_one():
    site_id, device_id = str(uuid4()), str(uuid4())
    engine, _ = _install_test_database()
    _bind(engine, site_id, device_id)
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with TestClient(app) as client:
            base = _base(site_id, device_id)
            older, newer = str(uuid4()), str(uuid4())
            assert client.post(f"{base}/commands", json=_command(older)).status_code == 201
            assert client.post(f"{base}/commands", json=_command(newer)).status_code == 201

            delivered = client.get(f"{base}/commands/next")
            assert delivered.status_code == 200
            assert delivered.json()["command_id"] == newer
            assert client.get(f"{base}/commands/next").status_code == 204
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_tracking_modes_require_angles():
    site_id, device_id = str(uuid4()), str(uuid4())
    engine, _ = _install_test_database()
    _bind(engine, site_id, device_id)
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with TestClient(app) as client:
            base = _base(site_id, device_id)
            payload = {
                "command_id": str(uuid4()),
                "mode": "MANUAL",
                "valid_for_ms": 500,
            }
            assert client.post(f"{base}/commands", json=payload).status_code == 422

            # STOP and HOME do not need angles.
            stop = dict(payload, mode="STOP")
            assert client.post(f"{base}/commands", json=stop).status_code == 201
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_angle_outside_mechanical_limits_is_rejected():
    site_id, device_id = str(uuid4()), str(uuid4())
    engine, _ = _install_test_database()
    _bind(engine, site_id, device_id)
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with TestClient(app) as client:
            base = _base(site_id, device_id)
            assert client.post(
                f"{base}/commands", json=_command(str(uuid4()), pan_target_deg=200.0)
            ).status_code == 422
            assert client.post(
                f"{base}/commands", json=_command(str(uuid4()), tilt_target_deg=10.0)
            ).status_code == 422
            assert client.post(
                f"{base}/commands", json=_command(str(uuid4()), valid_for_ms=5000)
            ).status_code == 422
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_expired_command_is_not_delivered():
    site_id, device_id = str(uuid4()), str(uuid4())
    command_id = str(uuid4())
    engine, factory = _install_test_database()
    _bind(engine, site_id, device_id)
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with TestClient(app) as client:
            base = _base(site_id, device_id)
            assert client.post(f"{base}/commands", json=_command(command_id)).status_code == 201

            with factory() as db:
                stored = db.get(PtzCommand, command_id)
                stored.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                db.commit()

            assert client.get(f"{base}/commands/next").status_code == 204
            with factory() as db:
                assert db.get(PtzCommand, command_id).status == "expired"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_device_scope_mismatch_is_rejected():
    site_id, device_id = str(uuid4()), str(uuid4())
    engine, _ = _install_test_database()
    _bind(engine, site_id, device_id)
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with TestClient(app) as client:
            foreign = f"/api/v1/sites/{site_id}/devices/{uuid4()}/ptz"
            assert client.post(f"{foreign}/commands", json=_command(str(uuid4()))).status_code == 403
            assert client.get(f"{foreign}/commands/next").status_code == 403
            assert client.get(f"{foreign}/state").status_code == 403
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_unbound_controller_cannot_issue_commands():
    """Without a binding the request must fail loudly, not address the controller itself."""
    site_id, device_id = str(uuid4()), str(uuid4())
    engine, _ = _install_test_database()
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with TestClient(app) as client:
            response = client.post(
                f"/api/v1/sites/{site_id}/devices/{device_id}/ptz/commands",
                json=_command(str(uuid4())),
            )
            assert response.status_code == 409
            assert response.json()["detail"] == "ptz_executor_not_configured"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_controller_command_is_delivered_to_the_bound_executor():
    site_id = str(uuid4())
    controller_id, executor_id = str(uuid4()), str(uuid4())
    engine, _ = _install_test_database()
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(PtzExecutor(controller_device_id=controller_id, site_id=site_id,
                           executor_device_id=executor_id))
        db.commit()

    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=controller_id, site_id=site_id
    )
    try:
        with TestClient(app) as client:
            issued = client.post(
                f"/api/v1/sites/{site_id}/devices/{controller_id}/ptz/commands",
                json=_command(str(uuid4()), mode="HOME"),
            )
            assert issued.status_code == 201, issued.text

            # The controller is not the executor, so it has nothing to pick up.
            assert client.get(
                f"/api/v1/sites/{site_id}/devices/{controller_id}/ptz/commands/next"
            ).status_code == 204

            app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
                id=executor_id, site_id=site_id
            )
            delivered = client.get(
                f"/api/v1/sites/{site_id}/devices/{executor_id}/ptz/commands/next"
            )
            assert delivered.status_code == 200, delivered.text
            assert delivered.json()["mode"] == "HOME"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
