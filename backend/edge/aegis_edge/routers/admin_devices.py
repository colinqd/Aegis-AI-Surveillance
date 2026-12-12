"""Site-administration device lifecycle routes.

Enrollment issues a device credential for up to `AEGIS_DEVICE_TOKEN_TTL_DAYS` (90 by default).
Before these routes existed `Device.revoked` was enforced at authentication but never written, so
a lost or compromised device could not be cut off and stayed valid for the whole TTL.

Revocation is not deletion: the device row, its recordings, its events and its audit trail all
stay, because destroying evidence to withdraw a credential would be the wrong trade.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis_edge.config import get_settings
from aegis_edge.db import get_db
from aegis_edge.models import Device, SiteUser
from aegis_edge.routers.admin import _audit, _scope
from aegis_edge.security import issue_token, require_site_roles, token_digest, token_expiry

router = APIRouter(prefix="/api/v1/admin/sites/{site_id}", tags=["site-administration"])


def _device_in_site(db: Session, site_id: str, device_id: str) -> Device:
    device = db.scalar(
        select(Device)
        .where(Device.id == device_id, Device.site_id == site_id)
        .with_for_update()
    )
    # A device outside the caller's site is reported as missing, not forbidden: the caller has
    # no business knowing it exists.
    if device is None:
        raise HTTPException(status_code=404, detail="device_not_found")
    return device


def _device_view(device: Device) -> dict:
    return {
        "device_id": device.id,
        "name": device.name,
        "platform": device.platform,
        "revoked": device.revoked,
        "token_expires_at": device.token_expires_at,
        "last_seen_at": device.last_seen_at,
        "created_at": device.created_at,
    }


@router.get("/devices")
def list_site_devices(
    site_id: str,
    user: SiteUser = Depends(require_site_roles("site_admin", "operator", "viewer")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    devices = db.scalars(
        select(Device).where(Device.site_id == site_id).order_by(Device.created_at)
    ).all()
    return {"site_id": site_id, "devices": [_device_view(device) for device in devices]}


@router.post("/devices/{device_id}/revoke")
def revoke_device(
    site_id: str,
    device_id: str,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    device = _device_in_site(db, site_id, device_id)
    if not device.revoked:
        device.revoked = True
        _audit(db, user, "DEVICE_REVOKED", "device", device.id,
               {"name": device.name, "platform": device.platform})
        db.commit()
    return _device_view(device)


@router.post("/devices/{device_id}/rotate-token")
def rotate_device_token(
    site_id: str,
    device_id: str,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    """Issues a fresh credential and returns it exactly once.

    Rotation is for a device that is still trusted but whose credential may have leaked. A
    revoked device stays revoked: rotating must not be a way to silently un-revoke one.
    """
    _scope(site_id, user)
    device = _device_in_site(db, site_id, device_id)
    if device.revoked:
        raise HTTPException(status_code=409, detail="device_revoked")

    raw_token = issue_token()
    device.token_hash = token_digest(raw_token)
    device.token_expires_at = token_expiry(get_settings().device_token_ttl_days)
    _audit(db, user, "DEVICE_TOKEN_ROTATED", "device", device.id,
           {"name": device.name, "token_expires_at": device.token_expires_at.isoformat()})
    db.commit()
    return {
        **_device_view(device),
        # Shown once; it is not retrievable afterwards because only the digest is stored.
        "device_token": raw_token,
        "rotated_at": datetime.now(timezone.utc),
    }
