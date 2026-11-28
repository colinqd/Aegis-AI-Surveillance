import hashlib
import os
import shutil
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from aegis_edge.main import app
from aegis_edge.db import Base, get_db
from aegis_edge.models import Event, RecordingSegment, EventRecordingSegment
from aegis_edge.routers import recordings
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


def _headers(device_id: str, segment_id: str, payload: bytes, digest: str | None = None):
    return {
        "Authorization": "Bearer test-device-token",
        "X-Device-ID": device_id,
        "Idempotency-Key": segment_id,
        "X-Content-SHA256": digest or hashlib.sha256(payload).hexdigest(),
        "X-Recording-Started-At": "1790000000000",
        "X-Recording-Ended-At": "1790000045000",
        "X-Recording-Codec": "video/avc",
        "Content-Type": "video/mp4",
    }


def test_recording_upload_is_digest_checked_and_idempotent(tmp_path, monkeypatch):
    site_id, device_id, segment_id = str(uuid4()), str(uuid4()), str(uuid4())
    monkeypatch.setattr(
        recordings,
        "get_settings",
        lambda: SimpleNamespace(recordings_dir=str(tmp_path), max_recording_bytes=1024 * 1024),
    )
    engine, factory = _install_test_database()
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=device_id, site_id=site_id
    )
    payload = b"test-mp4-payload"
    try:
        with TestClient(app) as client:
            url = f"/api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id}"
            headers = _headers(device_id, segment_id, payload)
            first = client.put(url, content=payload, headers=headers)
            assert first.status_code == 201
            assert first.json()["duplicate"] is False

            second = client.put(url, content=payload, headers=headers)
            assert second.status_code == 201
            assert second.json()["duplicate"] is True

            files = list(tmp_path.rglob(f"{segment_id}.mp4"))
            assert len(files) == 1
            assert files[0].read_bytes() == payload
            assert files[0].with_suffix(".json").is_file()
            with factory() as db:
                indexed = db.get(RecordingSegment, segment_id)
                assert indexed is not None
                assert indexed.sha256 == hashlib.sha256(payload).hexdigest()
                event_id = str(uuid4())
                db.add(Event(
                    id=event_id, site_id=site_id, device_id=device_id,
                    idempotency_key=str(uuid4()), event_type="person_detected",
                    severity="medium", confidence=0.9,
                    started_at=datetime.fromtimestamp(1790000000, tz=timezone.utc),
                    ended_at=datetime.fromtimestamp(1790000045, tz=timezone.utc),
                    metadata_json={},
                ))
                db.commit()
            linked = client.post(
                "/api/v1/events/" + event_id + "/recordings",
                json={"segment_ids": [segment_id]},
                headers={"Authorization": "Bearer test-device-token", "X-Device-ID": device_id},
            )
            assert linked.status_code == 200
            assert linked.json()["protected"] is True
            with factory() as db:
                indexed = db.get(RecordingSegment, segment_id)
                assert indexed.protected is True
                assert indexed.status == "PROTECTED"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_recording_upload_rejects_digest_mismatch(tmp_path, monkeypatch):
    site_id, device_id, segment_id = str(uuid4()), str(uuid4()), str(uuid4())
    monkeypatch.setattr(
        recordings,
        "get_settings",
        lambda: SimpleNamespace(recordings_dir=str(tmp_path), max_recording_bytes=1024 * 1024),
    )
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=device_id, site_id=site_id
    )
    payload = b"tampered-content"
    try:
        with TestClient(app) as client:
            url = f"/api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id}"
            headers = _headers(device_id, segment_id, payload, digest="0" * 64)
            response = client.put(url, content=payload, headers=headers)
            assert response.status_code == 422
            assert not list(tmp_path.rglob(f"{segment_id}.mp4"))
    finally:
        app.dependency_overrides.clear()



def test_recording_upload_returns_507_when_nas_reserve_is_exhausted(tmp_path, monkeypatch):
    site_id, device_id, segment_id = str(uuid4()), str(uuid4()), str(uuid4())
    monkeypatch.setattr(
        recordings,
        "get_settings",
        lambda: SimpleNamespace(
            recordings_dir=str(tmp_path),
            max_recording_bytes=1024 * 1024,
            min_recordings_free_bytes=1024,
        ),
    )
    monkeypatch.setattr(recordings.shutil, "disk_usage", lambda _: shutil._ntuple_diskusage(4096, 4000, 96))
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=device_id, site_id=site_id
    )
    payload = b"test-mp4-payload"
    try:
        with TestClient(app) as client:
            url = f"/api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id}"
            response = client.put(url, content=payload, headers=_headers(device_id, segment_id, payload))
            assert response.status_code == 507
            assert not list(tmp_path.rglob(f"{segment_id}.mp4"))
    finally:
        app.dependency_overrides.clear()
