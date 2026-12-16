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

from aegis_edge.db import Base, get_db
from aegis_edge.main import app
from aegis_edge.models import Device, SiteAdminAuditEvent
from aegis_edge.security import authenticate_device, authenticate_site_user, token_digest


def _client(site_id: str, role: str, device_id: str):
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

    principal = SimpleNamespace(id=str(uuid4()), site_id=site_id, role=role)
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[authenticate_site_user] = lambda: principal
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=device_id, site_id=site_id
    )
    return TestClient(app), factory, engine


def _clear(engine):
    app.dependency_overrides.clear()
    engine.dispose()


def _add_device(db, site_id: str, device_id: str, name: str = "Camera") -> None:
    db.add(
        Device(
            id=device_id,
            site_id=site_id,
            device_code=f"code-{device_id[:8]}",
            name=name,
            platform="android",
            app_version="0.2.0",
            capabilities={},
            token_hash=token_digest("original-token"),
            token_expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
        )
    )


@pytest.fixture
def stack():
    site_id, device_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "site_admin", device_id)
    with factory() as db:
        _add_device(db, site_id, device_id)
        db.commit()
    yield client, factory, site_id, device_id
    _clear(engine)


def test_revoke_sets_the_flag_and_audits(stack):
    client, factory, site_id, device_id = stack
    response = client.post(f"/api/v1/admin/sites/{site_id}/devices/{device_id}/revoke")
    assert response.status_code == 200, response.text
    assert response.json()["revoked"] is True

    with factory() as db:
        assert db.get(Device, device_id).revoked is True
        audit = db.query(SiteAdminAuditEvent).filter_by(action="DEVICE_REVOKED").one()
        assert audit.resource_id == device_id
        assert audit.actor_role == "site_admin"
        # The device row survives: revocation withdraws a credential, it does not delete evidence.
        assert db.get(Device, device_id) is not None


def test_revoke_is_idempotent_and_does_not_duplicate_audit(stack):
    client, factory, site_id, device_id = stack
    assert client.post(
        f"/api/v1/admin/sites/{site_id}/devices/{device_id}/revoke"
    ).status_code == 200
    assert client.post(
        f"/api/v1/admin/sites/{site_id}/devices/{device_id}/revoke"
    ).status_code == 200
    with factory() as db:
        assert db.query(SiteAdminAuditEvent).filter_by(action="DEVICE_REVOKED").count() == 1


def test_revoked_device_token_rotation_is_refused(stack):
    """Rotation must not become a back door that silently un-revokes a device."""
    client, factory, site_id, device_id = stack
    client.post(f"/api/v1/admin/sites/{site_id}/devices/{device_id}/revoke")
    response = client.post(f"/api/v1/admin/sites/{site_id}/devices/{device_id}/rotate-token")
    assert response.status_code == 409
    assert response.json()["detail"] == "device_revoked"


def test_rotate_token_replaces_the_digest_and_returns_it_once(stack):
    client, factory, site_id, device_id = stack
    with factory() as db:
        before = db.get(Device, device_id).token_hash

    response = client.post(f"/api/v1/admin/sites/{site_id}/devices/{device_id}/rotate-token")
    assert response.status_code == 200, response.text
    body = response.json()
    assert len(body["device_token"]) >= 24
    assert body["revoked"] is False

    with factory() as db:
        after = db.get(Device, device_id).token_hash
        assert after != before
        # Only the digest is stored, so the returned token cannot be read back later.
        assert after == token_digest(body["device_token"])

    # The old credential no longer matches the stored digest.
    assert token_digest("original-token") != after


def test_viewer_can_list_but_not_revoke(stack):
    site_id, device_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "viewer", device_id)
    try:
        with factory() as db:
            _add_device(db, site_id, device_id)
            db.commit()

        listing = client.get(f"/api/v1/admin/sites/{site_id}/devices")
        assert listing.status_code == 200
        assert [d["device_id"] for d in listing.json()["devices"]] == [device_id]

        assert client.post(
            f"/api/v1/admin/sites/{site_id}/devices/{device_id}/revoke"
        ).status_code == 403
        assert client.post(
            f"/api/v1/admin/sites/{site_id}/devices/{device_id}/rotate-token"
        ).status_code == 403
    finally:
        _clear(engine)


def test_operator_cannot_revoke(stack):
    site_id, device_id = str(uuid4()), str(uuid4())
    client, factory, engine = _client(site_id, "operator", device_id)
    try:
        with factory() as db:
            _add_device(db, site_id, device_id)
            db.commit()
        assert client.post(
            f"/api/v1/admin/sites/{site_id}/devices/{device_id}/revoke"
        ).status_code == 403
    finally:
        _clear(engine)


def test_cross_site_access_is_rejected(stack):
    client, _, site_id, device_id = stack
    foreign = str(uuid4())
    assert client.get(f"/api/v1/admin/sites/{foreign}/devices").status_code == 403
    assert client.post(
        f"/api/v1/admin/sites/{foreign}/devices/{device_id}/revoke"
    ).status_code == 403


def test_unknown_device_is_reported_as_missing(stack):
    client, _, site_id, _ = stack
    response = client.post(f"/api/v1/admin/sites/{site_id}/devices/{uuid4()}/revoke")
    assert response.status_code == 404
    assert response.json()["detail"] == "device_not_found"
