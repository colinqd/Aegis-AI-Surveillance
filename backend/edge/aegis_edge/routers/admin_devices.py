"""Site-administration device lifecycle routes.

Enrollment issues a device credential for up to `AEGIS_DEVICE_TOKEN_TTL_DAYS` (90 by default).
Before these routes existed `Device.revoked` was enforced at authentication but never written, so
a lost or compromised device could not be cut off and stayed valid for the whole TTL.

Revocation is not deletion: the device row, its recordings, its events and its audit trail all
stay, because destroying evidence to withdraw a credential would be the wrong trade.
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import Session, aliased

from aegis_edge.config import get_settings
from aegis_edge.db import get_db
from aegis_edge.models import Device, DeviceHeartbeat, SiteUser
from aegis_edge.routers.admin import _audit, _scope
from aegis_edge.security import (
    _as_utc,
    issue_token,
    require_site_roles,
    token_digest,
    token_expiry,
)

router = APIRouter(prefix="/api/v1/admin/sites/{site_id}", tags=["site-administration"])

# Three missed heartbeats at the 15 minute device cadence.
OFFLINE_AFTER_SECONDS = 45 * 60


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


def _device_view(device: Device, latest: DeviceHeartbeat | None = None,
                 now: datetime | None = None) -> dict:
    return {
        "device_id": device.id,
        "name": device.name,
        "platform": device.platform,
        "revoked": device.revoked,
        "token_expires_at": device.token_expires_at,
        "last_seen_at": device.last_seen_at,
        "created_at": device.created_at,
        **(device_health(device, latest, now)),
    }


def device_health(device: Device, latest: DeviceHeartbeat | None,
                  now: datetime | None = None) -> dict:
    """Summarises whether this device is doing its job.

    The heartbeat interval is 15 minutes, so a device that has not reported for three intervals
    is treated as offline rather than merely late: one missed beat is normal on a phone, three
    in a row is not. The component statuses come from the device itself, and are only meaningful
    while it is online - reporting a stale "ok" for a device that stopped hours ago is precisely
    the failure the operator needs to see.
    """
    now = now or datetime.now(timezone.utc)
    seen = _as_utc(device.last_seen_at)
    latest_at = _as_utc(latest.received_at) if latest is not None else None
    reference = latest_at or seen

    if device.revoked:
        state = "revoked"
    elif reference is None:
        state = "never_seen"
    elif (now - reference).total_seconds() > OFFLINE_AFTER_SECONDS:
        state = "offline"
    else:
        state = "online"

    # Component statuses are only trustworthy while the device is reporting.
    online = state == "online"
    return {
        "state": state,
        "last_heartbeat_at": latest_at,
        "heartbeat_age_seconds": int((now - reference).total_seconds()) if reference else None,
        "network_type": latest.network_type if latest else None,
        "camera_status": latest.camera_status if online and latest else None,
        "recording_status": latest.recording_status if online and latest else None,
        "ai_status": latest.ai_status if online and latest else None,
        "ptz_status": latest.ptz_status if online and latest else None,
        "battery_percent": latest.battery_percent if latest else None,
        "problems": _problems(state, latest, online),
    }


def _problems(state: str, latest: DeviceHeartbeat | None, online: bool) -> list[str]:
    """Machine-readable list of what is wrong, so the console need not re-derive it."""
    if state == "revoked":
        return ["device_revoked"]
    if state == "never_seen":
        return ["never_reported"]
    if state == "offline":
        return ["offline"]
    if latest is None:
        return []
    problems = []
    if latest.camera_status != "ok":
        problems.append("camera_" + latest.camera_status)
    if latest.recording_status != "ok":
        problems.append("recording_" + latest.recording_status)
    return problems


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
    latest = _latest_heartbeats(db, [device.id for device in devices])
    now = datetime.now(timezone.utc)
    return {
        "site_id": site_id,
        "devices": [_device_view(d, latest.get(d.id), now) for d in devices],
    }


def _latest_heartbeats(db: Session, device_ids: list[str]) -> dict[str, DeviceHeartbeat]:
    """Returns exactly one newest row per device without loading its full heartbeat history."""
    if not device_ids:
        return {}
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        statement = (
            select(DeviceHeartbeat)
            .where(DeviceHeartbeat.device_id.in_(device_ids))
            .distinct(DeviceHeartbeat.device_id)
            .order_by(DeviceHeartbeat.device_id, DeviceHeartbeat.id.desc())
        )
    else:
        ranked = (
            select(
                DeviceHeartbeat,
                func.row_number().over(
                    partition_by=DeviceHeartbeat.device_id,
                    order_by=DeviceHeartbeat.id.desc(),
                ).label("heartbeat_rank"),
            )
            .where(DeviceHeartbeat.device_id.in_(device_ids))
            .subquery()
        )
        latest = aliased(DeviceHeartbeat, ranked)
        statement = select(latest).where(ranked.c.heartbeat_rank == 1)
    rows = db.scalars(statement).unique().all()
    return {row.device_id: row for row in rows}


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
