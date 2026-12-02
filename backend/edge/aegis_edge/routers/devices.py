import hashlib
import hmac
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aegis_edge.config import get_settings
from aegis_edge.db import get_db
from aegis_edge.models import Device, DeviceHeartbeat, EnrollmentGrant
from aegis_edge.schemas import EnrollmentRequest, EnrollmentResponse, HeartbeatRequest
from aegis_edge.security import authenticate_device, issue_token, token_digest, token_expiry

router = APIRouter(prefix="/api/v1/devices", tags=["devices"])


def enrollment_digest(code: str) -> str:
    pepper = get_settings().token_pepper.get_secret_value().encode()
    return hmac.new(pepper, code.encode(), hashlib.sha256).hexdigest()


@router.post("/enroll", response_model=EnrollmentResponse, status_code=201)
def enroll(payload: EnrollmentRequest, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    grant = db.scalar(
        select(EnrollmentGrant)
        .where(EnrollmentGrant.code_hash == enrollment_digest(payload.enrollment_code))
        .with_for_update()
    )
    if not grant or grant.consumed_at is not None or grant.expires_at <= now:
        raise HTTPException(status_code=403, detail="invalid_or_expired_enrollment_code")

    if db.scalar(select(Device.id).where(Device.device_code == payload.device_code)):
        raise HTTPException(status_code=409, detail="device_code_already_enrolled")

    raw_token = issue_token()
    expires_at = token_expiry(get_settings().device_token_ttl_days)
    device = Device(
        site_id=grant.site_id,
        device_code=payload.device_code,
        name=payload.device_name,
        platform=payload.platform,
        app_version=payload.app_version,
        capabilities=payload.capabilities,
        token_hash=token_digest(raw_token),
        token_expires_at=expires_at,
    )
    grant.consumed_at = now
    db.add(device)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="device_code_already_enrolled")
    db.refresh(device)
    return EnrollmentResponse(
        device_id=device.id,
        site_id=device.site_id,
        device_token=raw_token,
        token_expires_at=expires_at,
    )


@router.post("/{device_id}/heartbeat", status_code=202)
def heartbeat(
    device_id: str,
    payload: HeartbeatRequest,
    device: Device = Depends(authenticate_device),
    db: Session = Depends(get_db),
):
    if device.id != device_id:
        raise HTTPException(status_code=403, detail="device_scope_mismatch")
    db.add(DeviceHeartbeat(device_id=device.id, **payload.model_dump()))
    device.last_seen_at = datetime.now(timezone.utc)
    db.commit()
    return {"accepted": True, "received_at": datetime.now(timezone.utc)}
