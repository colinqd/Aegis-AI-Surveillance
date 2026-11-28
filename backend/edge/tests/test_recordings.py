import hashlib
import os
from types import SimpleNamespace
from uuid import uuid4

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from fastapi.testclient import TestClient

from aegis_edge.main import app
from aegis_edge.routers import recordings
from aegis_edge.security import authenticate_device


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
    finally:
        app.dependency_overrides.clear()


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
