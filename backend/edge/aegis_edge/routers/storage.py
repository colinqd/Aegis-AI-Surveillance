import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from fastapi import APIRouter, Depends, HTTPException

from aegis_edge.config import get_settings
from aegis_edge.db import get_db
from aegis_edge.models import Device, EventRecordingSegment, RecordingSegment
from aegis_edge.security import authenticate_device

router = APIRouter(prefix="/api/v1/storage", tags=["storage"])


def ensure_recordings_storage_ready(settings) -> None:
    mount_path = getattr(settings, "recordings_mount_path", settings.recordings_dir)
    if getattr(settings, "require_recordings_mount", False) and not os.path.ismount(mount_path):
        raise HTTPException(status_code=503, detail="recordings_volume_not_mounted")
    if not os.path.isdir(mount_path):
        raise HTTPException(status_code=503, detail="recordings_volume_unavailable")


@router.get("")
def storage_status(device: Device = Depends(authenticate_device)):
    settings = get_settings()
    ensure_recordings_storage_ready(settings)
    os.makedirs(settings.recordings_dir, exist_ok=True)
    usage = shutil.disk_usage(settings.recordings_dir)
    minimum_free = settings.min_recordings_free_bytes
    return {
        "site_id": device.site_id,
        "device_id": device.id,
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "minimum_free_bytes": minimum_free,
        "accepting_recordings": usage.free >= minimum_free,
    }



@router.get("/retention/preview")
def retention_preview(
    limit: int = 500,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    if not 1 <= limit <= 2000:
        raise HTTPException(status_code=422, detail="invalid_limit")
    settings = get_settings()
    ensure_recordings_storage_ready(settings)
    now = datetime.now(timezone.utc)
    linked_to_event = exists(
        select(EventRecordingSegment.event_id).where(
            EventRecordingSegment.segment_id == RecordingSegment.id
        )
    )
    candidates = db.scalars(
        select(RecordingSegment).where(
            RecordingSegment.site_id == device.site_id,
            RecordingSegment.device_id == device.id,
            RecordingSegment.status == "READY",
            RecordingSegment.protected.is_(False),
            RecordingSegment.retention_until.is_not(None),
            RecordingSegment.retention_until <= now,
            ~linked_to_event,
        ).order_by(RecordingSegment.retention_until).limit(limit)
    ).all()
    root = Path(settings.recordings_dir)
    items = []
    missing_count = 0
    for segment in candidates:
        exists_on_disk = (root / segment.relative_path).is_file()
        if not exists_on_disk:
            missing_count += 1
        items.append({
            "segment_id": segment.id,
            "size_bytes": segment.size_bytes,
            "retention_until": segment.retention_until.isoformat(),
            "file_exists": exists_on_disk,
        })
    return {
        "mode": "preview_only",
        "automatic_deletion_enabled": False,
        "candidate_count": len(items),
        "candidate_bytes": sum(item["size_bytes"] for item in items),
        "missing_file_count": missing_count,
        "candidates": items,
    }
