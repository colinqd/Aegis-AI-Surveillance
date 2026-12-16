"""Site-local PTZ control channel.

The controller and the actuator are different processes: the Android device computes a
target and posts a short-lived command, while the ESP32 executor polls for the next command
and reports the state it actually applied. Edge is the rendezvous; it enforces expiry and
single consumption so a late or duplicate delivery cannot replay a stale target.
"""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis_edge import ptz_transport
from aegis_edge.db import get_db
from aegis_edge.models import Device, PtzCommand, PtzExecutor, PtzState
from aegis_edge.schemas import (
    PtzCommandDelivery,
    PtzCommandRequest,
    PtzCommandResponse,
    PtzStateRequest,
    PtzStateResponse,
)
from aegis_edge.security import authenticate_device

router = APIRouter(
    prefix="/api/v1/sites/{site_id}/devices/{device_id}/ptz",
    tags=["ptz"],
)


def _require_device_scope(site_id: str, device_id: str, device: Device) -> None:
    if device.id != device_id or device.site_id != site_id:
        raise HTTPException(status_code=403, detail="ptz_device_scope_mismatch")


def _as_utc(value: datetime) -> datetime:
    """Normalise stored timestamps.

    SQLite drops the offset, PostgreSQL keeps it; comparing them only works once both are
    timezone-aware, so the check is done in Python instead of in the query.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def resolve_executor(db: Session, site_id: str, controller_device_id: str) -> str:
    """Returns the executor device bound to this controller.

    The controller posts targets addressed to itself, but the command must be delivered to
    the executor that carries it out. Without a binding the request fails loudly instead of
    silently addressing the controller, which would look like a working command that never
    moves anything.
    """
    binding = db.get(PtzExecutor, controller_device_id)
    if binding is None or binding.site_id != site_id:
        raise HTTPException(status_code=409, detail="ptz_executor_not_configured")
    return binding.executor_device_id


def _lock_executor_device(db: Session, device_id: str) -> None:
    """Serializes command producers/consumers per executor on PostgreSQL.

    Locking pending rows alone cannot lock an empty result set: two producers could both observe
    no stale command and insert. The authenticated Device row is a stable mutex for this queue.
    SQLite tests retain their sequential behavior because FOR UPDATE is ignored there.
    """
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        # Execute the query even if authenticate_device already put the Device in the identity
        # map; Session.get() could otherwise return that object without taking the row lock.
        db.execute(
            select(Device.id).where(Device.id == device_id).with_for_update()
        ).scalar_one_or_none()


def create_command(
    db: Session,
    site_id: str,
    device_id: str,
    payload: PtzCommandRequest,
    controller_device_id: str | None = None,
) -> tuple[PtzCommand, bool]:
    """Stores a command and supersedes the device's pending one.

    Returns ``(command, duplicate)``. Shared by the device endpoint (the Android controller)
    and the site administration endpoint (the console), so the two callers cannot diverge on
    expiry or supersession behaviour.
    """
    _lock_executor_device(db, device_id)
    existing = db.get(PtzCommand, payload.command_id)
    if existing is not None:
        if existing.device_id != device_id or existing.site_id != site_id:
            raise HTTPException(status_code=409, detail="ptz_command_id_conflict")
        return existing, True

    now = datetime.now(timezone.utc)
    # Only the newest command may execute. An older pending command is superseded rather
    # than queued, so the mount never follows a target the controller abandoned.
    stale_query = select(PtzCommand).where(
        PtzCommand.device_id == device_id,
        PtzCommand.status == "pending",
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        # Serialize supersession with concurrent producers for the same executor. Without this
        # lock two transactions can each leave the other's pending command deliverable.
        stale_query = stale_query.with_for_update()
    stale = db.scalars(stale_query).all()
    for command in stale:
        command.status = "expired"

    issued = PtzCommand(
        id=payload.command_id,
        site_id=site_id,
        device_id=device_id,
        controller_device_id=controller_device_id,
        mode=payload.mode,
        track_id=payload.track_id,
        pan_target_deg=payload.pan_target_deg,
        tilt_target_deg=payload.tilt_target_deg,
        valid_for_ms=payload.valid_for_ms,
        issued_at=payload.issued_at or now,
        expires_at=now + timedelta(milliseconds=payload.valid_for_ms),
        status="pending",
    )
    db.add(issued)
    db.commit()
    # Mirror after commit: the database is authoritative, MQTT is a best-effort push.
    ptz_transport.publish_safely(ptz_transport.get_transport().publish_command, issued)
    return issued, False


@router.post("/commands", response_model=PtzCommandResponse, status_code=201)
def issue_command(
    site_id: str,
    device_id: str,
    payload: PtzCommandRequest,
    response: Response,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    _require_device_scope(site_id, device_id, device)

    # The controller addresses itself; Edge delivers to the bound executor.
    executor_device_id = resolve_executor(db, site_id, device_id)
    issued, duplicate = create_command(
        db, site_id, executor_device_id, payload, controller_device_id=device_id
    )
    if duplicate:
        # A retried command is accepted but did not create anything new.
        response.status_code = 200
    return PtzCommandResponse(
        command_id=issued.id, accepted=True, duplicate=duplicate, expires_at=issued.expires_at
    )


@router.get("/commands/next", response_model=PtzCommandDelivery, responses={204: {"description": "No pending command"}})
def next_command(
    site_id: str,
    device_id: str,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    _require_device_scope(site_id, device_id, device)
    _lock_executor_device(db, device_id)
    now = datetime.now(timezone.utc)
    command = db.scalars(
        select(PtzCommand)
        .where(
            PtzCommand.device_id == device_id,
            PtzCommand.status == "pending",
        )
        .order_by(PtzCommand.received_at.desc())
    ).first()
    if command is None:
        return Response(status_code=204)

    if _as_utc(command.expires_at) <= now:
        command.status = "expired"
        db.commit()
        return Response(status_code=204)

    command.status = "consumed"
    command.consumed_at = now
    db.commit()
    return PtzCommandDelivery(
        command_id=command.id,
        mode=command.mode,
        track_id=command.track_id,
        pan_target_deg=command.pan_target_deg,
        tilt_target_deg=command.tilt_target_deg,
        valid_for_ms=command.valid_for_ms,
        issued_at=command.issued_at,
        expires_at=command.expires_at,
        server_now_ms=int(now.timestamp() * 1000),
        expires_at_ms=int(_as_utc(command.expires_at).timestamp() * 1000),
    )


@router.post("/state", response_model=PtzStateResponse, status_code=202)
def report_state(
    site_id: str,
    device_id: str,
    payload: PtzStateRequest,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    _require_device_scope(site_id, device_id, device)
    now = datetime.now(timezone.utc)
    state = db.get(PtzState, device_id)
    if state is None:
        state = PtzState(device_id=device_id, site_id=site_id, mode=payload.mode, status=payload.status)
        db.add(state)
    state.command_id = payload.command_id
    state.mode = payload.mode
    state.pan_deg = payload.pan_deg
    state.tilt_deg = payload.tilt_deg
    state.status = payload.status
    state.reported_at = now
    db.commit()
    ptz_transport.publish_safely(ptz_transport.get_transport().publish_state, state)
    return PtzStateResponse(
        device_id=device_id,
        command_id=state.command_id,
        mode=state.mode,
        pan_deg=state.pan_deg,
        tilt_deg=state.tilt_deg,
        status=state.status,
        reported_at=now,
    )


@router.get("/state", response_model=PtzStateResponse)
def read_state(
    site_id: str,
    device_id: str,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    _require_device_scope(site_id, device_id, device)
    state = db.get(PtzState, device_id)
    if state is None:
        raise HTTPException(status_code=404, detail="ptz_state_not_reported")
    return PtzStateResponse(
        device_id=state.device_id,
        command_id=state.command_id,
        mode=state.mode,
        pan_deg=state.pan_deg,
        tilt_deg=state.tilt_deg,
        status=state.status,
        reported_at=state.reported_at,
    )
