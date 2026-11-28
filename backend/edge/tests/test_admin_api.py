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
from aegis_edge.models import SiteAdminAuditEvent, SiteStoragePolicy, SiteStoragePolicyAudit
from aegis_edge.security import authenticate_site_user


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
