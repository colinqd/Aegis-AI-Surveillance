import hashlib
import hmac
import json
import os
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import aiofiles
from fastapi import APIRouter, Depends, Header, HTTPException, Request

from aegis_edge.config import get_settings
from aegis_edge.models import Device
from aegis_edge.security import authenticate_device
from aegis_edge.routers.storage import ensure_recordings_storage_ready

router = APIRouter(
    prefix="/api/v1/sites/{site_id}/devices/{device_id}/recordings",
    tags=["recordings"],
)


@router.put("/{segment_id}", status_code=201)
async def upload_recording(
    site_id: str,
    device_id: str,
    segment_id: str,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key"),
    content_sha256: str = Header(alias="X-Content-SHA256"),
    started_at_ms: int = Header(alias="X-Recording-Started-At"),
    ended_at_ms: int = Header(alias="X-Recording-Ended-At"),
    codec: str = Header(alias="X-Recording-Codec"),
    device: Device = Depends(authenticate_device),
):
    try:
        uuid.UUID(site_id)
        uuid.UUID(device_id)
        uuid.UUID(segment_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid_recording_identifier")

    if device.id != device_id or device.site_id != site_id:
        raise HTTPException(status_code=403, detail="recording_device_scope_mismatch")
    if idempotency_key != segment_id:
        raise HTTPException(status_code=400, detail="idempotency_key_mismatch")
    if len(content_sha256) != 64 or any(c not in "0123456789abcdefABCDEF" for c in content_sha256):
        raise HTTPException(status_code=400, detail="invalid_sha256")
    if started_at_ms <= 0 or ended_at_ms <= started_at_ms:
        raise HTTPException(status_code=400, detail="invalid_recording_time_range")
    if codec != "video/avc":
        raise HTTPException(status_code=415, detail="unsupported_recording_codec")
    if request.headers.get("content-type", "").split(";", 1)[0].lower() != "video/mp4":
        raise HTTPException(status_code=415, detail="content_type_must_be_video_mp4")

    settings = get_settings()
    ensure_recordings_storage_ready(settings)
    started = datetime.fromtimestamp(started_at_ms / 1000, tz=timezone.utc)
    directory = (
        Path(settings.recordings_dir) / site_id / device_id
        / started.strftime("%Y") / started.strftime("%m") / started.strftime("%d")
    )
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{segment_id}.mp4"
    metadata_target = directory / f"{segment_id}.json"
    lock_path = directory / f".{segment_id}.lock"

    try:
        lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        try:
            if time.time() - lock_path.stat().st_mtime > LOCK_STALE_SECONDS:
                lock_path.unlink(missing_ok=True)
                lock_fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            else:
                raise HTTPException(status_code=409, detail="recording_upload_in_progress")
        except FileNotFoundError:
            raise HTTPException(status_code=409, detail="recording_upload_in_progress")

    os.close(lock_fd)
    temporary = directory / f".{segment_id}.{uuid.uuid4().hex}.part"
    metadata_tmp = directory / f".{segment_id}.{uuid.uuid4().hex}.json.part"
    try:
        if target.is_file():
            existing_digest = await _sha256_file(target)
            if hmac.compare_digest(existing_digest, content_sha256.lower()):
                return {"stored": True, "duplicate": True, "segment_id": segment_id}
            raise HTTPException(status_code=409, detail="segment_id_already_exists_with_different_digest")

        minimum_free = getattr(settings, "min_recordings_free_bytes", 0)
        declared_length = request.headers.get("content-length")
        try:
            expected_bytes = int(declared_length) if declared_length is not None else settings.max_recording_bytes
        except ValueError:
            raise HTTPException(status_code=400, detail="invalid_content_length")
        if expected_bytes < 0:
            raise HTTPException(status_code=400, detail="invalid_content_length")
        if expected_bytes > settings.max_recording_bytes:
            raise HTTPException(status_code=413, detail="recording_too_large")
        free_bytes = shutil.disk_usage(directory).free
        if free_bytes - expected_bytes < minimum_free:
            raise HTTPException(status_code=507, detail="nas_storage_below_minimum_free_space")

        digest = hashlib.sha256()
        byte_count = 0
        async with aiofiles.open(temporary, "wb") as output:
            async for chunk in request.stream():
                byte_count += len(chunk)
                if byte_count > settings.max_recording_bytes:
                    raise HTTPException(status_code=413, detail="recording_too_large")
                digest.update(chunk)
                await output.write(chunk)

        if byte_count == 0:
            raise HTTPException(status_code=400, detail="empty_recording")
        actual_digest = digest.hexdigest()
        if not hmac.compare_digest(actual_digest, content_sha256.lower()):
            raise HTTPException(status_code=422, detail="recording_digest_mismatch")

        metadata = {
            "segment_id": segment_id,
            "site_id": site_id,
            "device_id": device_id,
            "started_at_epoch_ms": started_at_ms,
            "ended_at_epoch_ms": ended_at_ms,
            "codec": codec,
            "content_type": "video/mp4",
            "size_bytes": byte_count,
            "sha256": actual_digest,
            "received_at": datetime.now(timezone.utc).isoformat(),
        }
        async with aiofiles.open(metadata_tmp, "w", encoding="utf-8") as output:
            await output.write(json.dumps(metadata, separators=(",", ":")))
        os.replace(temporary, target)
        os.replace(metadata_tmp, metadata_target)
        return {"stored": True, "duplicate": False, "segment_id": segment_id, "size_bytes": byte_count}
    finally:
        temporary.unlink(missing_ok=True)
        metadata_tmp.unlink(missing_ok=True)
        lock_path.unlink(missing_ok=True)


async def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    async with aiofiles.open(path, "rb") as source:
        while chunk := await source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


LOCK_STALE_SECONDS = 15 * 60
