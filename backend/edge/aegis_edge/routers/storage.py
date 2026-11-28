import os
import shutil

from fastapi import APIRouter, Depends, HTTPException

from aegis_edge.config import get_settings
from aegis_edge.models import Device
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
