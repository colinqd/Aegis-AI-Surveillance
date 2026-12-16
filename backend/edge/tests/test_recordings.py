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
from aegis_edge.models import (
    Event, RecordingSegment, EventRecordingSegment,
    SiteStoragePolicy, StorageQuotaReservation,
)
from aegis_edge.routers import recordings, storage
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
            assert linked.json()["protection"] == "retention_policy"
            with factory() as db:
                indexed = db.get(RecordingSegment, segment_id)
                assert indexed.protected is False
                assert indexed.status == "READY"
                assert indexed.retention_until is not None
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_committed_recording_replay_succeeds_without_double_reserving_quota(tmp_path, monkeypatch):
    site_id, device_id, segment_id = str(uuid4()), str(uuid4()), str(uuid4())
    monkeypatch.setattr(
        recordings,
        "get_settings",
        lambda: SimpleNamespace(
            recordings_dir=str(tmp_path), max_recording_bytes=1024 * 1024,
            min_recordings_free_bytes=0,
        ),
    )
    engine, factory = _install_test_database()
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=device_id, site_id=site_id
    )
    payload = b"quota-replay-payload"
    try:
        with factory() as db:
            db.add(SiteStoragePolicy(
                site_id=site_id, quota_bytes=10_000_000,
                warning_percent=80, critical_percent=90, enabled=True,
            ))
            db.commit()
        with TestClient(app) as client:
            url = f"/api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id}"
            headers = _headers(device_id, segment_id, payload)
            first = client.put(url, content=payload, headers=headers)
            assert first.status_code == 201, first.text
            second = client.put(url, content=payload, headers=headers)
            assert second.status_code == 201, second.text
            assert second.json()["duplicate"] is True
            assert second.json()["size_bytes"] == len(payload)

        with factory() as db:
            rows = db.query(StorageQuotaReservation).filter_by(segment_id=segment_id).all()
            assert len(rows) == 1
            assert rows[0].status == "COMMITTED"
            assert rows[0].reserved_bytes == len(payload)
            assert db.get(RecordingSegment, segment_id).size_bytes == len(payload)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_committed_recording_with_missing_file_can_be_restored(tmp_path, monkeypatch):
    site_id, device_id, segment_id = str(uuid4()), str(uuid4()), str(uuid4())
    monkeypatch.setattr(
        recordings,
        "get_settings",
        lambda: SimpleNamespace(
            recordings_dir=str(tmp_path), max_recording_bytes=1024 * 1024,
            min_recordings_free_bytes=0,
        ),
    )
    engine, factory = _install_test_database()
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=device_id, site_id=site_id
    )
    payload = b"restore-a-missing-recording"
    try:
        with factory() as db:
            db.add(SiteStoragePolicy(
                site_id=site_id, quota_bytes=10_000_000,
                warning_percent=80, critical_percent=90, enabled=True,
            ))
            db.commit()
        with TestClient(app) as client:
            url = f"/api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id}"
            headers = _headers(device_id, segment_id, payload)
            first = client.put(url, content=payload, headers=headers)
            assert first.status_code == 201, first.text
            stored_file = next(tmp_path.rglob(f"{segment_id}.mp4"))
            stored_file.unlink()

            changed_clock_headers = {
                **headers,
                "X-Recording-Started-At": "1800000000000",
                "X-Recording-Ended-At": "1800000045000",
            }
            restored = client.put(url, content=payload, headers=changed_clock_headers)
            assert restored.status_code == 201, restored.text
            assert restored.json()["duplicate"] is False
            assert stored_file.is_file()
            assert stored_file.read_bytes() == payload

        with factory() as db:
            reservation = db.get(StorageQuotaReservation, segment_id)
            assert reservation.status == "COMMITTED"
            assert reservation.reserved_bytes == len(payload)
            indexed = db.get(RecordingSegment, segment_id)
            assert recordings._as_epoch_ms(indexed.started_at) == 1790000000000
            assert recordings._as_epoch_ms(indexed.ended_at) == 1790000045000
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
    engine, _ = _install_test_database()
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
        engine.dispose()



def test_recording_lookup_reconciles_upload_state(tmp_path, monkeypatch):
    """A client that never saw the upload response can reconcile through this lookup."""
    site_id, device_id, segment_id = str(uuid4()), str(uuid4()), str(uuid4())
    monkeypatch.setattr(
        recordings,
        "get_settings",
        lambda: SimpleNamespace(recordings_dir=str(tmp_path), max_recording_bytes=1024 * 1024),
    )
    engine, _ = _install_test_database()
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(
        id=device_id, site_id=site_id
    )
    payload = b"reconcile-payload"
    auth = {"Authorization": "Bearer test-device-token", "X-Device-ID": device_id}
    try:
        with TestClient(app) as client:
            url = f"/api/v1/sites/{site_id}/devices/{device_id}/recordings/{segment_id}"
            upload = client.put(url, content=payload, headers=_headers(device_id, segment_id, payload))
            assert upload.status_code == 201

            found = client.get(url, headers=auth)
            assert found.status_code == 200
            body = found.json()
            assert body["segment_id"] == segment_id
            assert body["sha256"] == hashlib.sha256(payload).hexdigest()
            assert body["size_bytes"] == len(payload)

            missing = client.get(
                f"/api/v1/sites/{site_id}/devices/{device_id}/recordings/{uuid4()}", headers=auth
            )
            assert missing.status_code == 404

            foreign = client.get(
                f"/api/v1/sites/{site_id}/devices/{uuid4()}/recordings/{segment_id}", headers=auth
            )
            assert foreign.status_code == 403
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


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
    engine, _ = _install_test_database()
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
        engine.dispose()


def test_retention_preview_excludes_event_protected_recordings(tmp_path, monkeypatch):
    site_id, device_id = str(uuid4()), str(uuid4())
    expired = datetime(2020, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setattr(storage, "get_settings", lambda: SimpleNamespace(
        recordings_dir=str(tmp_path), recordings_mount_path=str(tmp_path),
        require_recordings_mount=False,
    ))
    engine, factory = _install_test_database()
    app.dependency_overrides[authenticate_device] = lambda: SimpleNamespace(id=device_id, site_id=site_id)
    try:
        with factory() as db:
            db.add_all([
                RecordingSegment(id=str(uuid4()), site_id=site_id, device_id=device_id,
                    started_at=expired, ended_at=expired, relative_path="candidate.mp4",
                    size_bytes=100, sha256="a" * 64, codec="video/avc", status="READY",
                    protected=False, retention_until=expired),
                RecordingSegment(id=str(uuid4()), site_id=site_id, device_id=device_id,
                    started_at=expired, ended_at=expired, relative_path="protected.mp4",
                    size_bytes=200, sha256="b" * 64, codec="video/avc", status="PROTECTED",
                    protected=True, retention_until=expired),
            ])
            db.commit()
        with TestClient(app) as client:
            response = client.get("/api/v1/storage/retention/preview", headers={
                "Authorization": "Bearer test-device-token", "X-Device-ID": device_id,
            })
        assert response.status_code == 200
        data = response.json()
        assert data["mode"] == "preview_only"
        assert data["automatic_deletion_enabled"] is False
        assert data["candidate_count"] == 1
        assert data["candidates"][0]["size_bytes"] == 100
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
