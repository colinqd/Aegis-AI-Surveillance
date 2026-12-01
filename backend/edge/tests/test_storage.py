import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from aegis_edge.main import app
from aegis_edge.db import Base, get_db
from aegis_edge.routers import storage
from aegis_edge.security import authenticate_device


def test_storage_status_reports_capacity_for_authenticated_device(tmp_path, monkeypatch):
    site_id, device_id = str(uuid4()), str(uuid4())
    monkeypatch.setattr(
        storage,
        "get_settings",
        lambda: SimpleNamespace(
            recordings_mount_path=str(tmp_path),
            recordings_dir=str(tmp_path / "recordings"),
            require_recordings_mount=False,
            min_recordings_free_bytes=1024,
        ),
    )
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda _: SimpleNamespace(total=4096, used=1024, free=3072))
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
        id=device_id, site_id=site_id
    )
    try:
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/storage",
                headers={"Authorization": "Bearer test-device-token", "X-Device-ID": device_id},
            )
            assert response.status_code == 200
            assert response.json()["site_id"] == site_id
            assert response.json()["accepting_recordings"] is True
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_storage_guard_fails_closed_when_nas_mount_is_missing(tmp_path, monkeypatch):
    settings = SimpleNamespace(
        recordings_mount_path=str(tmp_path),
        recordings_dir=str(tmp_path / "recordings"),
        require_recordings_mount=True,
    )
    monkeypatch.setattr(storage.os.path, "ismount", lambda _: False)
    with pytest.raises(HTTPException) as error:
        storage.ensure_recordings_storage_ready(settings)
    assert error.value.status_code == 503
    assert error.value.detail == "recordings_volume_not_mounted"
