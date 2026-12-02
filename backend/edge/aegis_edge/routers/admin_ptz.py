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
from aegis_edge.models import Device, PtzExecutor, PtzState, SiteUser
from aegis_edge.routers.admin import READ_ROLES, WRITE_ROLES, _audit, _scope
from aegis_edge.routers.ptz import create_command
from aegis_edge.schemas import (
    PtzCommandRequest,
    PtzCommandResponse,
    PtzExecutorBinding,
    PtzExecutorBindingRequest,
    SitePtzCommandRequest,
)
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
        binding = db.get(PtzExecutor, device.id)
        entries.append({
            "device_id": device.id,
            "name": device.name,
            "platform": device.platform,
            "revoked": device.revoked,
            "bound_executor_device_id": binding.executor_device_id if binding else None,
            "mode": state.mode if state else None,
            "pan_deg": state.pan_deg if state else None,
            "tilt_deg": state.tilt_deg if state else None,
            "status": state.status if state else None,
            "command_id": state.command_id if state else None,
            "reported_at": state.reported_at.isoformat() if state and state.reported_at else None,
        })

    return {"site_id": site_id, "devices": entries}


@router.get("/ptz/executors")
def list_ptz_executors(
    site_id: str,
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    bindings = db.scalars(
        select(PtzExecutor).where(PtzExecutor.site_id == site_id)
        .order_by(PtzExecutor.bound_at)
    ).all()
    return {
        "site_id": site_id,
        "bindings": [
            {
                "controller_device_id": binding.controller_device_id,
                "executor_device_id": binding.executor_device_id,
                "bound_at": binding.bound_at.isoformat() if binding.bound_at else None,
            }
            for binding in bindings
        ],
    }


@router.put("/ptz/executors/{controller_device_id}", response_model=PtzExecutorBinding)
def bind_ptz_executor(
    site_id: str,
    controller_device_id: str,
    payload: PtzExecutorBindingRequest,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    """Binds a controller to the executor that carries out its targets.

    Both devices must belong to the same site; the binding is what lets a controller address
    an executor without the two sharing a credential.
    """
    _scope(site_id, user)
    controller = db.get(Device, controller_device_id)
    if controller is None or controller.site_id != site_id:
        raise HTTPException(status_code=404, detail="ptz_controller_not_found")
    executor = db.get(Device, payload.executor_device_id)
    if executor is None or executor.site_id != site_id:
        raise HTTPException(status_code=404, detail="ptz_executor_device_not_found")

    binding = db.get(PtzExecutor, controller_device_id)
    if binding is None:
        binding = PtzExecutor(controller_device_id=controller_device_id, site_id=site_id)
        db.add(binding)
    binding.executor_device_id = payload.executor_device_id
    binding.bound_by = user.id
    _audit(
        db, user, "ptz_executor_bound", "device", controller_device_id,
        {"executor_device_id": payload.executor_device_id},
    )
    db.commit()
    return PtzExecutorBinding(
        controller_device_id=binding.controller_device_id,
        executor_device_id=binding.executor_device_id,
        bound_at=binding.bound_at,
    )


@router.delete("/ptz/executors/{controller_device_id}", status_code=204)
def unbind_ptz_executor(
    site_id: str,
    controller_device_id: str,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    binding = db.get(PtzExecutor, controller_device_id)
    if binding is None or binding.site_id != site_id:
        raise HTTPException(status_code=404, detail="ptz_executor_binding_not_found")
    _audit(
        db, user, "ptz_executor_unbound", "device", controller_device_id,
        {"executor_device_id": binding.executor_device_id},
    )
    db.delete(binding)
    db.commit()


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
    # The operator may select the controller; the command still has to reach its mount.
    # Resolve the binding so the console cannot produce a command that nobody executes.
    binding = db.get(PtzExecutor, device.id)
    if binding is not None and binding.site_id == site_id:
        executor_id = binding.executor_device_id
        controller_id = device.id
    else:
        executor_id = device.id
        controller_id = None

    issued, duplicate = create_command(
        db, site_id, executor_id, command, controller_device_id=controller_id
    )
    _audit(
        db, user, "ptz_command_issued", "device", executor_id,
        {"command_id": issued.id, "mode": issued.mode,
         "pan_target_deg": issued.pan_target_deg, "tilt_target_deg": issued.tilt_target_deg,
         "selected_device_id": device.id, "controller_device_id": controller_id},
    )
    db.commit()
    return PtzCommandResponse(
        command_id=issued.id, accepted=True, duplicate=duplicate, expires_at=issued.expires_at
    )
