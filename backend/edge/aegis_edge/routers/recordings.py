import hashlib
import hmac
import json
import os
import re
import shutil
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiofiles
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis_edge.config import get_settings
from aegis_edge.db import get_db
from aegis_edge.models import (
    Device, Event, EventRecordingSegment, RecordingSegment, StorageQuotaReservation,
)
from aegis_edge.security import authenticate_device
from aegis_edge.routers.storage import ensure_recordings_storage_ready
from aegis_edge.storage_reservations import adjust_reservation, release_reservation, renew_reservation, reserve_quota
from aegis_edge.retention_policy import event_retention_deadline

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
    db: Session = Depends(get_db),
):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,35}", site_id):
        raise HTTPException(status_code=400, detail="invalid_site_id")
    try:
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

    indexed = db.scalar(select(RecordingSegment).where(
        RecordingSegment.id == segment_id
    ).with_for_update())
    if indexed is not None:
        if indexed.site_id != site_id or indexed.device_id != device_id or indexed.sha256 != content_sha256.lower():
            raise HTTPException(status_code=409, detail="recording_index_conflict")
        if indexed.status in {"DELETE_PENDING", "TRASHED", "DELETED", "MISSING"}:
            raise HTTPException(status_code=409, detail="recording_segment_not_available")

    settings = get_settings()
    ensure_recordings_storage_ready(settings)
    started = datetime.fromtimestamp(started_at_ms / 1000, tz=timezone.utc)
    storage_root = Path(settings.recordings_dir)
    if indexed is not None:
        # Retries may carry a corrected or reset device clock. The committed index, not the new
        # request's date headers, identifies where the original bytes belong.
        target = _safe_recording_path(storage_root, indexed.relative_path)
        if target.name != f"{segment_id}.mp4":
            raise HTTPException(status_code=409, detail="recording_index_path_conflict")
        directory = target.parent
    else:
        directory = (
            storage_root / site_id / device_id
            / started.strftime("%Y") / started.strftime("%m") / started.strftime("%d")
        )
        target = directory / f"{segment_id}.mp4"
    directory.mkdir(parents=True, exist_ok=True)
    metadata_target = directory / f"{segment_id}.json"
    lock_path = directory / f".{segment_id}.lock"
    replay = indexed is not None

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
                if indexed is None:
                    # An orphan file with no index row is not a committed replay. Admit it through
                    # the normal reservation/index path rather than silently inventing an index.
                    quota_reserved = reserve_quota(db, site_id, device_id, segment_id, target.stat().st_size)
                    _upsert_recording_index(
                        db, segment_id, site_id, device_id, started, datetime.fromtimestamp(ended_at_ms / 1000, tz=timezone.utc),
                        str(target.relative_to(storage_root)), target.stat().st_size,
                        existing_digest, codec, reservation_id=segment_id if quota_reserved else None,
                    )
                else:
                    # The index and quota reservation were committed by the first upload. A lost
                    # response must be acknowledged without consuming quota a second time.
                    db.rollback()
                return {
                    "stored": True,
                    "duplicate": True,
                    "segment_id": segment_id,
                    "size_bytes": target.stat().st_size,
                }
            raise HTTPException(status_code=409, detail="segment_id_already_exists_with_different_digest")

        minimum_free = getattr(settings, "min_recordings_free_bytes", 0)
        declared_length = request.headers.get("content-length")
        body_limit = indexed.size_bytes if replay and indexed.size_bytes > 0 else settings.max_recording_bytes
        try:
            expected_bytes = (
                indexed.size_bytes if replay and indexed.size_bytes > 0
                else int(declared_length) if declared_length is not None
                else settings.max_recording_bytes
            )
        except ValueError:
            raise HTTPException(status_code=400, detail="invalid_content_length")
        if expected_bytes < 0:
            raise HTTPException(status_code=400, detail="invalid_content_length")
        if expected_bytes > body_limit:
            raise HTTPException(status_code=413, detail="recording_too_large")
        free_bytes = shutil.disk_usage(directory).free
        if free_bytes - expected_bytes < minimum_free:
            raise HTTPException(status_code=507, detail="nas_storage_below_minimum_free_space")

        reservation = db.get(StorageQuotaReservation, segment_id) if replay else None
        reservation_already_committed = reservation is not None and reservation.status == "COMMITTED"
        if reservation_already_committed:
            # This byte count is already part of site_storage_usage(). Re-uploading a missing file
            # restores those bytes; it must not reserve them a second time.
            quota_reserved = False
        else:
            quota_reserved = reserve_quota(db, site_id, device_id, segment_id, max(1, expected_bytes))

        digest = hashlib.sha256()
        byte_count = 0
        last_reservation_renewal = time.monotonic()
        async with aiofiles.open(temporary, "wb") as output:
            async for chunk in request.stream():
                byte_count += len(chunk)
                if byte_count > body_limit:
                    raise HTTPException(status_code=413, detail="recording_too_large")
                digest.update(chunk)
                await output.write(chunk)
                if quota_reserved and time.monotonic() - last_reservation_renewal >= 60:
                    renew_reservation(db, segment_id)
                    last_reservation_renewal = time.monotonic()

        if byte_count == 0:
            raise HTTPException(status_code=400, detail="empty_recording")
        actual_digest = digest.hexdigest()
        if not hmac.compare_digest(actual_digest, content_sha256.lower()):
            raise HTTPException(status_code=422, detail="recording_digest_mismatch")
        if replay and byte_count != indexed.size_bytes:
            raise HTTPException(status_code=409, detail="recording_replay_size_conflict")

        if quota_reserved:
            adjust_reservation(db, site_id, device_id, segment_id, byte_count)

        indexed_started = _as_epoch_ms(indexed.started_at) if replay else started_at_ms
        indexed_ended = _as_epoch_ms(indexed.ended_at) if replay else ended_at_ms
        metadata = {
            "segment_id": segment_id,
            "site_id": site_id,
            "device_id": device_id,
            "started_at_epoch_ms": indexed_started,
            "ended_at_epoch_ms": indexed_ended,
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
        _upsert_recording_index(
            db, segment_id, site_id, device_id,
            indexed.started_at if replay else started,
            indexed.ended_at if replay else datetime.fromtimestamp(ended_at_ms / 1000, tz=timezone.utc),
            str(target.relative_to(storage_root)), byte_count, actual_digest, codec,
            reservation_id=segment_id if quota_reserved else None,
        )
        return {"stored": True, "duplicate": False, "segment_id": segment_id, "size_bytes": byte_count}
    finally:
        temporary.unlink(missing_ok=True)
        metadata_tmp.unlink(missing_ok=True)
        if 'quota_reserved' in locals() and quota_reserved:
            release_reservation(db, segment_id)
        lock_path.unlink(missing_ok=True)


async def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    async with aiofiles.open(path, "rb") as source:
        while chunk := await source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


LOCK_STALE_SECONDS = 15 * 60


def _as_epoch_ms(value: datetime) -> int:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp() * 1000)


def _safe_recording_path(root: Path, relative_path: str) -> Path:
    """Resolves a stored relative path without letting it escape the recording root."""
    resolved_root = root.resolve()
    candidate = (resolved_root / relative_path).resolve(strict=False)
    if candidate == resolved_root or resolved_root not in candidate.parents:
        raise HTTPException(status_code=409, detail="recording_index_path_conflict")
    return candidate


def _upsert_recording_index(
    db: Session, segment_id: str, site_id: str, device_id: str,
    started_at: datetime, ended_at: datetime, relative_path: str,
    size_bytes: int, digest: str, codec: str, reservation_id: str | None = None,
) -> None:
    segment = db.get(RecordingSegment, segment_id)
    if segment is None:
        segment = RecordingSegment(
            id=segment_id, site_id=site_id, device_id=device_id,
            started_at=started_at, ended_at=ended_at, relative_path=relative_path,
            size_bytes=size_bytes, sha256=digest, codec=codec, status="READY",
            retention_until=started_at + timedelta(days=getattr(get_settings(), "recording_retention_days", 30)),
        )
        db.add(segment)
    else:
        if segment.site_id != site_id or segment.device_id != device_id or segment.sha256 != digest:
            raise HTTPException(status_code=409, detail="recording_index_conflict")
        if segment.status in {"DELETE_PENDING", "TRASHED", "DELETED", "MISSING"}:
            raise HTTPException(status_code=409, detail="recording_segment_not_available")
        segment.relative_path = relative_path
        segment.size_bytes = size_bytes
        segment.status = "PROTECTED" if segment.protected else "READY"
    if reservation_id is not None:
        reservation = db.get(StorageQuotaReservation, reservation_id)
        if reservation is None or reservation.status != "ACTIVE":
            db.rollback()
            raise HTTPException(status_code=409, detail="quota_reservation_not_active")
        reservation.status = "COMMITTED"
        reservation.actual_bytes = size_bytes
        reservation.reserved_bytes = size_bytes
        reservation.committed_at = datetime.now(timezone.utc)
        reservation.updated_at = reservation.committed_at
    db.commit()


class EventRecordingLinkRequest(BaseModel):
    segment_ids: list[str] = Field(min_length=1, max_length=200)



event_recording_router = APIRouter(prefix="/api/v1/events", tags=["recordings"])


@event_recording_router.get("/{event_id}/recordings")
def event_recordings(
    event_id: str,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    event = db.scalar(select(Event).where(Event.id == event_id, Event.device_id == device.id, Event.site_id == device.site_id))
    if event is None:
        raise HTTPException(status_code=404, detail="event_not_found")
    rows = db.execute(
        select(RecordingSegment).join(EventRecordingSegment, EventRecordingSegment.segment_id == RecordingSegment.id)
        .where(EventRecordingSegment.event_id == event_id)
        .order_by(RecordingSegment.started_at)
    ).scalars().all()
    return {"event_id": event_id, "recordings": [_recording_summary(s) for s in rows]}




@event_recording_router.post("/{event_id}/recordings")
def link_event_recordings(
    event_id: str,
    payload: EventRecordingLinkRequest,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    event = db.scalar(select(Event).where(Event.id == event_id, Event.device_id == device.id, Event.site_id == device.site_id))
    if event is None:
        raise HTTPException(status_code=404, detail="event_not_found")
    if len(set(payload.segment_ids)) != len(payload.segment_ids):
        raise HTTPException(status_code=422, detail="duplicate_segment_ids")
    segments = db.scalars(select(RecordingSegment).where(
        RecordingSegment.id.in_(payload.segment_ids),
        RecordingSegment.device_id == device.id,
        RecordingSegment.site_id == device.site_id,
    ).with_for_update()).all()
    if len(segments) != len(payload.segment_ids):
        raise HTTPException(status_code=404, detail="recording_segment_not_found")
    for segment in segments:
        if segment.status not in {"READY", "PROTECTED"}:
            raise HTTPException(status_code=409, detail="recording_segment_not_available_for_link")
        if db.get(EventRecordingSegment, {"event_id": event_id, "segment_id": segment.id}) is None:
            db.add(EventRecordingSegment(event_id=event_id, segment_id=segment.id))
        deadline = event_retention_deadline(db, event)
        if segment.retention_until is None or segment.retention_until < deadline:
            segment.retention_until = deadline
        # Event association extends retention; it is not an indefinite legal hold.
    db.commit()
    return {
        "event_id": event_id,
        "linked_segment_ids": [s.id for s in segments],
        "retention_until": max((s.retention_until for s in segments if s.retention_until), default=None),
        "protection": "retention_policy",
    }


@router.get("/{segment_id}")
def get_recording(
    site_id: str,
    device_id: str,
    segment_id: str,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    """Return one indexed recording.

    Clients use this to reconcile an upload whose HTTP exchange ended without a readable
    response, for example when the server rejected an early request and closed the
    connection while the body was still being written.
    """
    if device.id != device_id or device.site_id != site_id:
        raise HTTPException(status_code=403, detail="recording_device_scope_mismatch")
    try:
        uuid.UUID(segment_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="invalid_recording_identifier")
    segment = db.get(RecordingSegment, segment_id)
    if segment is None or segment.device_id != device_id or segment.site_id != site_id:
        raise HTTPException(status_code=404, detail="recording_segment_not_found")
    return _recording_summary(segment)


@router.get("")
def list_recordings(
    site_id: str,
    device_id: str,
    limit: int = 100,
    offset: int = 0,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id or device.site_id != site_id:
        raise HTTPException(status_code=403, detail="recording_device_scope_mismatch")
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(status_code=422, detail="invalid_pagination")
    rows = db.scalars(
        select(RecordingSegment).where(
            RecordingSegment.site_id == site_id, RecordingSegment.device_id == device_id
        ).order_by(RecordingSegment.started_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"recordings": [_recording_summary(s) for s in rows], "limit": limit, "offset": offset}


def _recording_summary(segment: RecordingSegment) -> dict:
    return {
        "segment_id": segment.id, "started_at": segment.started_at.isoformat(),
        "ended_at": segment.ended_at.isoformat(), "size_bytes": segment.size_bytes,
        "sha256": segment.sha256, "codec": segment.codec, "status": segment.status,
        "protected": segment.protected, "retention_until": segment.retention_until.isoformat() if segment.retention_until else None,
    }
