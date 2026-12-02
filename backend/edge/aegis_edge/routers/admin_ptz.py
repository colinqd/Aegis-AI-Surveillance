"""Site-administration view of the PTZ channel.

The device controller posts commands with its own device credential. Operators also need to
see the mount state and to reposition it manually from the console, which authenticates as a
site user. These routes reuse the same command creation logic so expiry and supersession
behave identically for both callers, and every console-issued command is audited.
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis_edge.db import get_db
from aegis_edge.models import Device, PtzState, SiteUser
from aegis_edge.routers.admin import READ_ROLES, WRITE_ROLES, _audit, _scope
from aegis_edge.routers.ptz import create_command
from aegis_edge.schemas import PtzCommandRequest, PtzCommandResponse, SitePtzCommandRequest
from aegis_edge.security import require_site_roles

router = APIRouter(prefix="/api/v1/admin/sites/{site_id}", tags=["site-administration"])


@router.get("/ptz")
def list_ptz_devices(
    site_id: str,
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    devices = db.scalars(
        select(Device).where(Device.site_id == site_id).order_by(Device.created_at)
    ).all()
    states = {
        state.device_id: state
        for state in db.scalars(select(PtzState).where(PtzState.site_id == site_id)).all()
    }

    entries = []
    for device in devices:
        state = states.get(device.id)
        entries.append({
            "device_id": device.id,
            "name": device.name,
            "platform": device.platform,
            "revoked": device.revoked,
            "mode": state.mode if state else None,
            "pan_deg": state.pan_deg if state else None,
            "tilt_deg": state.tilt_deg if state else None,
            "status": state.status if state else None,
            "command_id": state.command_id if state else None,
            "reported_at": state.reported_at.isoformat() if state and state.reported_at else None,
        })

    return {"site_id": site_id, "devices": entries}


@router.post("/ptz/commands", response_model=PtzCommandResponse, status_code=201)
def issue_site_ptz_command(
    site_id: str,
    payload: SitePtzCommandRequest,
    user: SiteUser = Depends(require_site_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    device = db.get(Device, payload.device_id)
    if device is None or device.site_id != site_id:
        raise HTTPException(status_code=404, detail="ptz_device_not_found")

    command = PtzCommandRequest(
        command_id=payload.command_id or str(uuid.uuid4()),
        mode=payload.mode,
        pan_target_deg=payload.pan_target_deg,
        tilt_target_deg=payload.tilt_target_deg,
        valid_for_ms=payload.valid_for_ms,
        issued_at=datetime.now(timezone.utc),
    )
    issued, duplicate = create_command(db, site_id, device.id, command)
    _audit(
        db, user, "ptz_command_issued", "device", device.id,
        {"command_id": issued.id, "mode": issued.mode,
         "pan_target_deg": issued.pan_target_deg, "tilt_target_deg": issued.tilt_target_deg},
    )
    db.commit()
    return PtzCommandResponse(
        command_id=issued.id, accepted=True, duplicate=duplicate, expires_at=issued.expires_at
    )
