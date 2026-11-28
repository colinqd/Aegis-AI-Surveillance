import shutil
from fastapi import APIRouter, Depends

from aegis_edge.config import get_settings
from aegis_edge.models import Device
from aegis_edge.security import authenticate_device

router = APIRouter(prefix="/api/v1/storage", tags=["storage"])


@router.get("")
def storage_status(device: Device = Depends(authenticate_device)):
    settings = get_settings()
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
