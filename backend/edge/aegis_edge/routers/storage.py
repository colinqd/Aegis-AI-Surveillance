import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from fastapi import APIRouter, Depends, HTTPException

from aegis_edge.config import get_settings
from aegis_edge.db import get_db
from aegis_edge.models import (
    Device, RecordingLegalHold, RecordingSegment, SiteStoragePolicy, StorageQuotaReservation,
)
from aegis_edge.security import authenticate_device

router = APIRouter(prefix="/api/v1/storage", tags=["storage"])

QUOTA_STATUSES = ("READY", "PROTECTED", "DELETE_PENDING", "TRASHED", "MISSING")


def ensure_recordings_storage_ready(settings) -> None:
    mount_path = getattr(settings, "recordings_mount_path", settings.recordings_dir)
    if getattr(settings, "require_recordings_mount", False) and not os.path.ismount(mount_path):
        raise HTTPException(status_code=503, detail="recordings_volume_not_mounted")
    if not os.path.isdir(mount_path):
        raise HTTPException(status_code=503, detail="recordings_volume_unavailable")


def site_storage_usage(db: Session, site_id: str) -> int:
    value = db.scalar(
        select(func.coalesce(func.sum(RecordingSegment.size_bytes), 0)).where(
            RecordingSegment.site_id == site_id,
            RecordingSegment.status.in_(QUOTA_STATUSES),
        )
    )
    return int(value or 0)


def quota_state(used_bytes: int, policy: SiteStoragePolicy | None, reserved_bytes: int = 0) -> dict:
    if policy is None or not policy.enabled:
        return {
            "configured": policy is not None,
            "enabled": bool(policy.enabled) if policy else False,
            "quota_bytes": policy.quota_bytes if policy else None,
            "used_bytes": used_bytes,
            "remaining_bytes": None,
            "reserved_bytes": reserved_bytes,
            "effective_used_bytes": used_bytes + reserved_bytes,
            "used_percent": None,
            "status": "unconfigured" if policy is None else "disabled",
            "accepting_recordings": True,
        }
    quota = policy.quota_bytes
    effective_used = used_bytes + reserved_bytes
    percent = (effective_used * 100.0 / quota) if quota else 100.0
    if effective_used >= quota:
        status = "exhausted"
    elif percent >= policy.critical_percent:
        status = "critical"
    elif percent >= policy.warning_percent:
        status = "warning"
    else:
        status = "normal"
    return {
        "configured": True,
        "enabled": True,
        "quota_bytes": quota,
        "used_bytes": used_bytes,
        "remaining_bytes": max(0, quota - effective_used),
        "reserved_bytes": reserved_bytes,
        "effective_used_bytes": effective_used,
        "used_percent": round(percent, 2),
        "warning_percent": policy.warning_percent,
        "critical_percent": policy.critical_percent,
        "status": status,
        "accepting_recordings": effective_used < quota,
    }


@router.get("")
def storage_status(
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    ensure_recordings_storage_ready(settings)
    os.makedirs(settings.recordings_dir, exist_ok=True)
    usage = shutil.disk_usage(settings.recordings_dir)
    minimum_free = settings.min_recordings_free_bytes
    policy = db.get(SiteStoragePolicy, device.site_id)
    reserved = int(db.scalar(select(func.coalesce(func.sum(StorageQuotaReservation.reserved_bytes), 0)).where(
        StorageQuotaReservation.site_id == device.site_id, StorageQuotaReservation.status == "ACTIVE",
        StorageQuotaReservation.expires_at > datetime.now(timezone.utc))) or 0)
    quota = quota_state(site_storage_usage(db, device.site_id), policy, reserved)
    volume_accepting = usage.free >= minimum_free
    return {
        "site_id": device.site_id,
        "device_id": device.id,
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
        "minimum_free_bytes": minimum_free,
        "volume_accepting_recordings": volume_accepting,
        "site_quota": quota,
        "accepting_recordings": volume_accepting and quota["accepting_recordings"],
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
    active_legal_hold = exists(
        select(RecordingLegalHold.id).where(
            RecordingLegalHold.segment_id == RecordingSegment.id,
            RecordingLegalHold.released_at.is_(None),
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
            ~active_legal_hold,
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
