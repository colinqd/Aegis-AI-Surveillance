import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from aegis_edge.config import get_settings
from aegis_edge.db import get_db
from aegis_edge.models import Device


def issue_token() -> str:
    return secrets.token_urlsafe(48)


def token_digest(token: str) -> str:
    pepper = get_settings().token_pepper.get_secret_value().encode()
    return hmac.new(pepper, token.encode(), hashlib.sha256).hexdigest()


def verify_digest(token: str, expected: str) -> bool:
    return hmac.compare_digest(token_digest(token), expected)


def _as_utc(value: datetime | None) -> datetime | None:
    """Normalises a database timestamp for comparison.

    PostgreSQL returns timezone-aware values, but SQLite drops the offset, so comparing a stored
    expiry against an aware `now` raises TypeError there. Normalising in one place keeps every
    expiry check identical across backends.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def authenticate_device(
    authorization: str | None = Header(default=None),
    x_device_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Device:
    if not authorization or not authorization.startswith("Bearer ") or not x_device_id:
        raise HTTPException(status_code=401, detail="device_authentication_required")
    token = authorization.removeprefix("Bearer ").strip()
    device = db.get(Device, x_device_id)
    now = datetime.now(timezone.utc)
    expires_at = _as_utc(device.token_expires_at) if device is not None else None
    if (
        not device
        or device.revoked
        or expires_at is None
        or expires_at <= now
        or not verify_digest(token, device.token_hash)
    ):
        raise HTTPException(status_code=401, detail="invalid_device_credentials")
    return device


def token_expiry(days: int) -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=days)


from aegis_edge.models import SiteUser


def authenticate_site_user(
    authorization: str | None = Header(default=None),
    x_site_user_id: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> SiteUser:
    if not authorization or not authorization.startswith("Bearer ") or not x_site_user_id:
        raise HTTPException(status_code=401, detail="site_user_authentication_required")
    token = authorization.removeprefix("Bearer ").strip()
    user = db.get(SiteUser, x_site_user_id)
    now = datetime.now(timezone.utc)
    expires_at = user.expires_at if user is not None else now
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if (user is None or user.revoked or expires_at <= now
            or not verify_digest(token, user.token_hash)):
        raise HTTPException(status_code=401, detail="invalid_site_user_credentials")
    return user


def require_site_roles(*roles: str):
    allowed = set(roles)
    def dependency(user: SiteUser = Depends(authenticate_site_user)) -> SiteUser:
        if user.role not in allowed:
            raise HTTPException(status_code=403, detail="insufficient_site_role")
        return user
    return dependency
