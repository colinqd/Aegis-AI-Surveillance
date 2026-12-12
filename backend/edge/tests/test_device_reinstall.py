import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.db import Base, get_db
from aegis_edge.main import app
from aegis_edge.models import Device, EnrollmentGrant
from aegis_edge.routers.devices import enrollment_digest


@pytest.fixture
def stack():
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
    yield factory, engine
    app.dependency_overrides.clear()
    engine.dispose()


def _grant(factory, site_id: str, code: str | None = None):
    # Each grant must be distinct: code_hash is unique, and a reinstall consumes a fresh one.
    code = code or f"enroll-{uuid4()}-code-abcdef"
    with factory() as db:
        db.add(
            EnrollmentGrant(
                site_id=site_id,
                code_hash=enrollment_digest(code),
                expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
            )
        )
        db.commit()
    return code


def _enroll(client, code: str, device_code: str, name: str = "Xiaomi M2012K10C"):
    return client.post(
        "/api/v1/devices/enroll",
        json={
            "enrollment_code": code,
            "device_code": device_code,
            "device_name": name,
            "platform": "android",
            "app_version": "0.2.0",
            "capabilities": {"camera": True},
        },
    )


def test_first_enrollment_creates_a_device(stack):
    factory, _ = stack
    site_id = str(uuid4())
    code = _grant(factory, site_id)
    device_code = str(uuid4())
    with TestClient(app) as client:
        response = _enroll(client, code, device_code)
    assert response.status_code == 201, response.text
    assert response.json()["site_id"] == site_id

    with factory() as db:
        assert db.query(Device).filter_by(device_code=device_code).count() == 1


def test_reinstall_reuses_the_existing_device_row(stack):
    """The regression this guards: a reinstall used to create a second device row."""
    factory, _ = stack
    site_id = str(uuid4())
    device_code = str(uuid4())

    with TestClient(app) as client:
        first = _enroll(client, _grant(factory, site_id), device_code)
        assert first.status_code == 201
        device_id = first.json()["device_id"]

        second = _enroll(client, _grant(factory, site_id), device_code, name="Renamed")
        assert second.status_code == 200, second.text
        assert second.json()["device_id"] == device_id, "reinstall must keep the same identity"

    with factory() as db:
        devices = db.query(Device).filter_by(device_code=device_code).all()
        assert len(devices) == 1
        assert devices[0].name == "Renamed"
        assert devices[0].revoked is False


def test_reinstall_rotates_the_credential(stack):
    factory, _ = stack
    site_id = str(uuid4())
    device_code = str(uuid4())
    with TestClient(app) as client:
        first = _enroll(client, _grant(factory, site_id), device_code)
        second = _enroll(client, _grant(factory, site_id), device_code)
    assert first.json()["device_token"] != second.json()["device_token"]


def test_revoked_device_cannot_re_enroll(stack):
    """Re-enrolling must not become a way to undo an administrative revocation."""
    factory, _ = stack
    site_id = str(uuid4())
    device_code = str(uuid4())
    with TestClient(app) as client:
        first = _enroll(client, _grant(factory, site_id), device_code)
        device_id = first.json()["device_id"]

    with factory() as db:
        db.get(Device, device_id).revoked = True
        db.commit()

    with TestClient(app) as client:
        blocked = _enroll(client, _grant(factory, site_id), device_code)
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "device_revoked"


def test_same_hardware_cannot_be_enrolled_into_another_site(stack):
    factory, _ = stack
    site_a, site_b = str(uuid4()), str(uuid4())
    device_code = str(uuid4())
    with TestClient(app) as client:
        assert _enroll(client, _grant(factory, site_a), device_code).status_code == 201
        moved = _enroll(client, _grant(factory, site_b), device_code)
    assert moved.status_code == 409
    assert moved.json()["detail"] == "device_code_enrolled_elsewhere"


def test_enrollment_code_is_single_use(stack):
    factory, _ = stack
    site_id = str(uuid4())
    code = _grant(factory, site_id)
    with TestClient(app) as client:
        assert _enroll(client, code, str(uuid4())).status_code == 201
        reused = _enroll(client, code, str(uuid4()))
    assert reused.status_code == 403
    assert reused.json()["detail"] == "invalid_or_expired_enrollment_code"
