import os
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from aegis_edge.db import Base, get_db
from aegis_edge.main import app
from aegis_edge.models import SiteAdminAuditEvent, SiteCapacitySnapshot, SiteStoragePolicy, SiteStoragePolicyAudit, SiteUser
from aegis_edge.security import authenticate_site_user, token_digest


def _client_for(principal):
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
    app.dependency_overrides[authenticate_site_user] = lambda: principal
    return TestClient(app), factory, engine


def _clear(engine):
    app.dependency_overrides.clear()
    engine.dispose()


def test_viewer_can_read_retention_policy_but_cannot_change_it():
    site_id = str(uuid4())
    viewer = SimpleNamespace(id=str(uuid4()), site_id=site_id, role="viewer")
    client, factory, engine = _client_for(viewer)
    try:
        response = client.get(f"/api/v1/admin/sites/{site_id}/retention-policies")
        assert response.status_code == 200
        response = client.put(f"/api/v1/admin/sites/{site_id}/retention-policies", json={
            "event_type": "fall_detected", "severity": "critical", "retention_days": 365,
        })
        assert response.status_code == 403
        response = client.put(f"/api/v1/admin/sites/{site_id}/storage-policy", json={
            "quota_bytes": 1024 ** 3, "warning_percent": 80,
            "critical_percent": 90, "enabled": True,
        })
        assert response.status_code == 403
    finally:
        _clear(engine)


def test_site_admin_updates_quota_with_audit_records():
    site_id = str(uuid4())
    admin = SimpleNamespace(id=str(uuid4()), site_id=site_id, role="site_admin")
    client, factory, engine = _client_for(admin)
    try:
        response = client.put(f"/api/v1/admin/sites/{site_id}/storage-policy", json={
            "quota_bytes": 2 * 1024 ** 4, "warning_percent": 80,
            "critical_percent": 92, "enabled": True,
        })
        assert response.status_code == 200, response.text
        with factory() as db:
            policy = db.get(SiteStoragePolicy, site_id)
            assert policy.quota_bytes == 2 * 1024 ** 4
            assert db.query(SiteStoragePolicyAudit).count() == 1
            audit = db.query(SiteAdminAuditEvent).one()
            assert audit.action == "STORAGE_POLICY_CREATED"
            assert audit.actor_user_id == admin.id
    finally:
        _clear(engine)


def test_site_scope_is_enforced_even_for_site_admin():
    site_id, other_site = str(uuid4()), str(uuid4())
    admin = SimpleNamespace(id=str(uuid4()), site_id=site_id, role="site_admin")
    client, factory, engine = _client_for(admin)
    try:
        response = client.get(f"/api/v1/admin/sites/{other_site}/retention-policies")
        assert response.status_code == 403
        assert response.json()["detail"] == "site_scope_mismatch"
    finally:
        _clear(engine)



def test_site_admin_can_create_user_and_token_is_stored_as_digest():
    site_id = str(uuid4())
    admin = SimpleNamespace(id=str(uuid4()), site_id=site_id, role="site_admin")
    client, factory, engine = _client_for(admin)
    try:
        response = client.post(f"/api/v1/admin/sites/{site_id}/users", json={
            "email": "operator@example.test", "display_name": "Night Operator",
            "role": "operator", "ttl_days": 30,
        })
        assert response.status_code == 201, response.text
        payload = response.json()
        assert payload["access_token"]
        with factory() as db:
            user = db.get(SiteUser, payload["user_id"])
            assert user.token_hash == token_digest(payload["access_token"])
            assert user.token_hash != payload["access_token"]
            audit = db.query(SiteAdminAuditEvent).one()
            assert audit.action == "SITE_USER_CREATED"
    finally:
        _clear(engine)


def test_capacity_history_is_site_scoped():
    site_id, other_site = str(uuid4()), str(uuid4())
    viewer = SimpleNamespace(id=str(uuid4()), site_id=site_id, role="viewer")
    client, factory, engine = _client_for(viewer)
    try:
        with factory() as db:
            db.add(SiteCapacitySnapshot(
                site_id=site_id, volume_total_bytes=1000, volume_used_bytes=600,
                volume_free_bytes=400, indexed_recording_bytes=500,
                reserved_bytes=20, quota_bytes=900, quota_enabled=True,
            ))
            db.add(SiteCapacitySnapshot(
                site_id=other_site, volume_total_bytes=2000, volume_used_bytes=1000,
                volume_free_bytes=1000, indexed_recording_bytes=800,
                reserved_bytes=0, quota_bytes=None, quota_enabled=False,
            ))
            db.commit()
        response = client.get(f"/api/v1/admin/sites/{site_id}/capacity-history")
        assert response.status_code == 200
        rows = response.json()["snapshots"]
        assert len(rows) == 1
        assert rows[0]["indexed_recording_bytes"] == 500
    finally:
        _clear(engine)


def test_current_site_identity_returns_server_authoritative_role():
    site_id = str(uuid4())
    admin = SimpleNamespace(
        id=str(uuid4()), site_id=site_id, role="site_admin",
        email="admin@example.test", display_name="Site Admin",
        expires_at=None,
    )
    client, factory, engine = _client_for(admin)
    try:
        response = client.get(f"/api/v1/admin/sites/{site_id}/me")
        assert response.status_code == 200
        assert response.json()["user_id"] == admin.id
        assert response.json()["role"] == "site_admin"
        assert response.json()["site_id"] == site_id
    finally:
        _clear(engine)


def test_current_site_identity_rejects_cross_site_access():
    site_id, other_site = str(uuid4()), str(uuid4())
    viewer = SimpleNamespace(id=str(uuid4()), site_id=site_id, role="viewer")
    client, factory, engine = _client_for(viewer)
    try:
        response = client.get(f"/api/v1/admin/sites/{other_site}/me")
        assert response.status_code == 403
        assert response.json()["detail"] == "site_scope_mismatch"
    finally:
        _clear(engine)
