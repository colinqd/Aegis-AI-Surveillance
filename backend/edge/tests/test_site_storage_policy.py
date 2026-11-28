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
from aegis_edge.models import RecordingSegment, SiteStoragePolicy
from aegis_edge.routers import recordings, storage
from aegis_edge.security import authenticate_device


def install_database():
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
    return engine, factory


def test_capacity_status_reports_site_quota_and_warning(tmp_path, monkeypatch):
    site_id, device_id = str(uuid4()), str(uuid4())
    monkeypatch.setattr(storage, "get_settings", lambda: SimpleNamespace(
        recordings_mount_path=str(tmp_path), recordings_dir=str(tmp_path / "recordings"),
        require_recordings_mount=False, min_recordings_free_bytes=1024,
    ))
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda _: SimpleNamespace(
        total=10000, used=2000, free=8000,
    ))
    engine, factory = install_database()
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with factory() as db:
            db.add(SiteStoragePolicy(
                site_id=site_id, quota_bytes=1000, warning_percent=80,
                critical_percent=90, enabled=True,
            ))
            db.add(RecordingSegment(
                id=str(uuid4()), site_id=site_id, device_id=device_id,
                started_at=datetime.now(timezone.utc), ended_at=datetime.now(timezone.utc),
                relative_path="sample.mp4", size_bytes=850, sha256="a" * 64,
                codec="video/avc", status="READY", protected=False,
            ))
            db.commit()
        with TestClient(app) as client:
            response = client.get("/api/v1/storage", headers={
                "Authorization": "Bearer test-device-token", "X-Device-ID": device_id,
            })
        assert response.status_code == 200
        body = response.json()
        assert body["site_quota"]["used_bytes"] == 850
        assert body["site_quota"]["used_percent"] == 85.0
        assert body["site_quota"]["status"] == "warning"
        assert body["accepting_recordings"] is True
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_upload_rejects_when_site_quota_would_be_exceeded(tmp_path, monkeypatch):
    import hashlib

    site_id, device_id, segment_id = str(uuid4()), str(uuid4()), str(uuid4())
    monkeypatch.setattr(recordings, "get_settings", lambda: SimpleNamespace(
        recordings_dir=str(tmp_path), recordings_mount_path=str(tmp_path),
        require_recordings_mount=False, max_recording_bytes=1024 * 1024,
        min_recordings_free_bytes=0, recording_retention_days=30,
    ))
    monkeypatch.setattr(recordings, "ensure_recordings_storage_ready", lambda _: None)
    monkeypatch.setattr(recordings.shutil, "disk_usage", lambda _: SimpleNamespace(
        total=10_000_000, used=1000, free=9_999_000,
    ))
    engine, factory = install_database()
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    payload = b"quota-test-payload"
    headers = {
        "Authorization": "Bearer test-device-token", "X-Device-ID": device_id,
        "Idempotency-Key": segment_id, "X-Content-SHA256": hashlib.sha256(payload).hexdigest(),
        "X-Recording-Started-At": "1790000000000", "X-Recording-Ended-At": "1790000045000",
        "X-Recording-Codec": "video/avc", "Content-Type": "video/mp4",
    }
    try:
        with factory() as db:
            db.add(SiteStoragePolicy(
                site_id=site_id, quota_bytes=10, warning_percent=8,
                critical_percent=9, enabled=True,
            ))
            db.commit()
        with TestClient(app) as client:
            response = client.put(
                f"/api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id}",
                content=payload, headers=headers,
            )
        assert response.status_code == 507
        assert response.json()["detail"]["code"] == "site_storage_quota_exceeded"
        assert not list(tmp_path.rglob(f"{segment_id}.mp4"))
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
