import os
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.db import Base, get_db
from aegis_edge.main import app
from aegis_edge.models import Device, PtzCommand, PtzExecutor, PtzState, SiteAdminAuditEvent
from aegis_edge.security import authenticate_device, authenticate_site_user


def _client(site_id: str, role: str, device_id: str):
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
    app.dependency_overrides[authenticate_site_user] = lambda: SimpleNamespace(
        id=str(uuid4()), site_id=site_id, role=role
    )
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=device_id, site_id=site_id
    )
    return TestClient(app), factory, engine


def _clear(engine):
    app.dependency_overrides.clear()
    engine.dispose()


def test_viewer_reads_state_but_cannot_command():
    site_id, device_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "viewer", device_id)
    try:
        with factory() as db:
            db.add(Device(id=device_id, site_id=site_id, device_code="code-1", name="Mount",
                          platform="linux", app_version="0.2.0", capabilities={},
                          token_hash="a" * 64,
                          token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc)))
            db.commit()

        listing = client.get(f"/api/v1/admin/sites/{site_id}/ptz")
        assert listing.status_code == 200
        assert listing.json()["devices"][0]["device_id"] == device_id
        assert listing.json()["devices"][0]["mode"] is None

        issued = client.post(f"/api/v1/admin/sites/{site_id}/ptz/commands", json={
            "device_id": device_id, "mode": "HOME",
        })
        assert issued.status_code == 403
    finally:
        _clear(engine)


def test_operator_issues_command_that_reaches_the_device_channel():
    site_id, device_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "operator", device_id)
    try:
        with factory() as db:
            db.add(Device(id=device_id, site_id=site_id, device_code="code-1", name="Mount",
                          platform="linux", app_version="0.2.0", capabilities={},
                          token_hash="a" * 64,
                          token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc)))
            db.commit()

        issued = client.post(f"/api/v1/admin/sites/{site_id}/ptz/commands", json={
            "device_id": device_id, "mode": "MANUAL",
            "pan_target_deg": 120.0, "tilt_target_deg": 70.0, "valid_for_ms": 900,
        })
        assert issued.status_code == 201, issued.text
        command_id = issued.json()["command_id"]

        # The device-side executor must receive exactly what the console issued.
        delivered = client.get(f"/api/v1/sites/{site_id}/devices/{device_id}/ptz/commands/next")
        assert delivered.status_code == 200, delivered.text
        body = delivered.json()
        assert body["command_id"] == command_id
        assert body["mode"] == "MANUAL"
        assert body["pan_target_deg"] == 120.0
        assert body["tilt_target_deg"] == 70.0

        with factory() as db:
            audit = db.query(SiteAdminAuditEvent).filter_by(action="ptz_command_issued").one()
            assert audit.resource_id == device_id
            assert audit.details["mode"] == "MANUAL"
    finally:
        _clear(engine)


def test_executor_state_is_visible_to_the_console():
    site_id, device_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "viewer", device_id)
    try:
        with factory() as db:
            db.add(Device(id=device_id, site_id=site_id, device_code="code-1", name="Mount",
                          platform="linux", app_version="0.2.0", capabilities={},
                          token_hash="a" * 64,
                          token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc)))
            db.commit()

        reported = client.post(f"/api/v1/sites/{site_id}/devices/{device_id}/ptz/state", json={
            "command_id": None, "mode": "HOME", "pan_deg": 90.0, "tilt_deg": 90.0,
            "status": "applied",
        })
        assert reported.status_code == 202

        listing = client.get(f"/api/v1/admin/sites/{site_id}/ptz")
        entry = listing.json()["devices"][0]
        assert entry["mode"] == "HOME"
        assert entry["status"] == "applied"
        assert entry["pan_deg"] == 90.0
        assert entry["reported_at"] is not None
    finally:
        _clear(engine)


def test_command_validation_applies_to_console_requests():
    site_id, device_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "site_admin", device_id)
    try:
        with factory() as db:
            db.add(Device(id=device_id, site_id=site_id, device_code="code-1", name="Mount",
                          platform="linux", app_version="0.2.0", capabilities={},
                          token_hash="a" * 64,
                          token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc)))
            db.commit()

        # MANUAL needs both angles.
        assert client.post(f"/api/v1/admin/sites/{site_id}/ptz/commands", json={
            "device_id": device_id, "mode": "MANUAL",
        }).status_code == 422
        # Out-of-range target.
        assert client.post(f"/api/v1/admin/sites/{site_id}/ptz/commands", json={
            "device_id": device_id, "mode": "MANUAL",
            "pan_target_deg": 200.0, "tilt_target_deg": 90.0,
        }).status_code == 422
        # Unknown device.
        assert client.post(f"/api/v1/admin/sites/{site_id}/ptz/commands", json={
            "device_id": str(uuid4()), "mode": "STOP",
        }).status_code == 404
    finally:
        _clear(engine)


def test_cross_site_console_access_is_rejected():
    site_id, device_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "site_admin", device_id)
    try:
        foreign = str(uuid4())
        assert client.get(f"/api/v1/admin/sites/{foreign}/ptz").status_code == 403
        assert client.post(f"/api/v1/admin/sites/{foreign}/ptz/commands", json={
            "device_id": device_id, "mode": "STOP",
        }).status_code == 403
    finally:
        _clear(engine)


def _add_device(db, site_id: str, device_id: str, name: str, token_char: str) -> None:
    db.add(Device(id=device_id, site_id=site_id, device_code=name, name=name,
                  platform="linux", app_version="0.2.0", capabilities={},
                  token_hash=token_char * 64,
                  token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc)))


def test_site_admin_binds_a_controller_to_an_executor():
    site_id = str(uuid4())
    controller_id, executor_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "site_admin", controller_id)
    try:
        with factory() as db:
            _add_device(db, site_id, controller_id, "Phone", "a")
            _add_device(db, site_id, executor_id, "Mount", "b")
            db.commit()

        bound = client.put(
            f"/api/v1/admin/sites/{site_id}/ptz/executors/{controller_id}",
            json={"executor_device_id": executor_id},
        )
        assert bound.status_code == 200, bound.text
        assert bound.json()["executor_device_id"] == executor_id

        listing = client.get(f"/api/v1/admin/sites/{site_id}/ptz/executors")
        assert listing.status_code == 200
        assert listing.json()["bindings"][0]["controller_device_id"] == controller_id

        # The controller now addresses the executor.
        issued = client.post(
            f"/api/v1/sites/{site_id}/devices/{controller_id}/ptz/commands",
            json={"command_id": str(uuid4()), "mode": "HOME", "valid_for_ms": 800},
        )
        assert issued.status_code == 201, issued.text

        app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
            id=executor_id, site_id=site_id
        )
        delivered = client.get(
            f"/api/v1/sites/{site_id}/devices/{executor_id}/ptz/commands/next"
        )
        assert delivered.status_code == 200, delivered.text
        assert delivered.json()["mode"] == "HOME"

        with factory() as db:
            audit = db.query(SiteAdminAuditEvent).filter_by(action="ptz_executor_bound").one()
            assert audit.resource_id == controller_id
            assert audit.details["executor_device_id"] == executor_id
    finally:
        _clear(engine)


def test_only_site_admin_can_bind_an_executor():
    site_id = str(uuid4())
    controller_id, executor_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "operator", controller_id)
    try:
        with factory() as db:
            _add_device(db, site_id, controller_id, "Phone", "a")
            _add_device(db, site_id, executor_id, "Mount", "b")
            db.commit()

        response = client.put(
            f"/api/v1/admin/sites/{site_id}/ptz/executors/{controller_id}",
            json={"executor_device_id": executor_id},
        )
        assert response.status_code == 403
        # Reading the bindings stays available to any role.
        assert client.get(f"/api/v1/admin/sites/{site_id}/ptz/executors").status_code == 200
    finally:
        _clear(engine)


def test_binding_rejects_devices_outside_the_site():
    site_id = str(uuid4())
    controller_id = str(uuid4())
    client, factory, engine = _client(site_id, "site_admin", controller_id)
    try:
        with factory() as db:
            _add_device(db, site_id, controller_id, "Phone", "a")
            db.commit()

        response = client.put(
            f"/api/v1/admin/sites/{site_id}/ptz/executors/{controller_id}",
            json={"executor_device_id": str(uuid4())},
        )
        assert response.status_code == 404
        assert response.json()["detail"] == "ptz_executor_device_not_found"
    finally:
        _clear(engine)


def test_console_command_to_a_controller_reaches_its_executor():
    """Selecting the phone in the console must still move its mount."""
    site_id = str(uuid4())
    controller_id, executor_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "operator", controller_id)
    try:
        with factory() as db:
            _add_device(db, site_id, controller_id, "Phone", "a")
            _add_device(db, site_id, executor_id, "Mount", "b")
            db.add(PtzExecutor(controller_device_id=controller_id, site_id=site_id,
                               executor_device_id=executor_id))
            db.commit()

        issued = client.post(f"/api/v1/admin/sites/{site_id}/ptz/commands", json={
            "device_id": controller_id, "mode": "MANUAL",
            "pan_target_deg": 120.0, "tilt_target_deg": 70.0,
        })
        assert issued.status_code == 201, issued.text

        # The controller must not accumulate commands addressed to itself.
        app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
            id=controller_id, site_id=site_id
        )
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
        body = delivered.json()
        assert body["pan_target_deg"] == 120.0
        assert body["tilt_target_deg"] == 70.0

        listing = client.get(f"/api/v1/admin/sites/{site_id}/ptz")
        entry = next(d for d in listing.json()["devices"] if d["device_id"] == controller_id)
        assert entry["bound_executor_device_id"] == executor_id
    finally:
        _clear(engine)
