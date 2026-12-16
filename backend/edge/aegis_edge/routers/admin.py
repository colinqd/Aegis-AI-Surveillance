"""Site-scoped administration APIs for storage governance and recording evidence."""
from __future__ import annotations

import os
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from aegis_edge.config import get_settings
from aegis_edge.db import get_db
from aegis_edge.legal_hold import place_hold, release_hold
from aegis_edge.models import (
    Event, EventRecordingSegment, RecordingLegalHold, RecordingRetentionAudit, RecordingSegment, SiteAdminAuditEvent, SiteCapacitySnapshot, SiteEventRetentionPolicy,
    SiteEventRetentionPolicyAudit, SiteStoragePolicy, SiteStoragePolicyAudit,
    SiteUser, StorageQuotaReservation,
)
from aegis_edge.retention import _safe_path
from aegis_edge.retention_policy import recompute_linked_retention
from aegis_edge.routers.storage import ensure_recordings_storage_ready, quota_state, site_storage_usage
from aegis_edge.security import _as_utc, issue_token, require_site_roles, token_digest

router = APIRouter(prefix="/api/v1/admin/sites/{site_id}", tags=["site-administration"])

# How much of the buffer the view samples. Bounded so the endpoint stays cheap on a site
# with months of footage.
BUFFER_SAMPLE_LIMIT = 500
BUFFER_EVENT_LOOKBACK = 500
# Matches the device's protection margin: an event protects the footage around it.
BUFFER_PROTECT_SECONDS = 150
READ_ROLES = ("site_admin", "operator", "viewer")
WRITE_ROLES = ("site_admin", "operator")


def _scope(site_id: str, user: SiteUser) -> None:
    if user.site_id != site_id:
        raise HTTPException(status_code=403, detail="site_scope_mismatch")


def _audit(db: Session, user: SiteUser, action: str, resource_type: str,
           resource_id: str | None = None, details: dict | None = None) -> None:
    db.add(SiteAdminAuditEvent(
        site_id=user.site_id, actor_user_id=user.id, actor_role=user.role,
        action=action, resource_type=resource_type, resource_id=resource_id,
        details=details or {},
    ))


class StoragePolicyUpdate(BaseModel):
    quota_bytes: int = Field(gt=0, le=9_223_372_036_854_775_807)
    warning_percent: int = Field(ge=1, le=99)
    critical_percent: int = Field(ge=2, le=100)
    enabled: bool = True


class EventRetentionPolicyUpdate(BaseModel):
    event_type: str = Field(min_length=1, max_length=64)
    severity: str = Field(pattern="^(info|low|medium|high|critical)$")
    retention_days: int = Field(ge=1, le=3650)
    # Default preserves the historical "future links only" behavior. Explicit opt-in is required
    # because recomputation can extend deadlines for evidence already nearing deletion.
    recompute_existing: bool = False
    recompute_limit: int = Field(default=10000, ge=1, le=100000)


class SiteUserCreate(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    display_name: str = Field(min_length=1, max_length=160)
    role: str = Field(pattern="^(site_admin|operator|viewer)$")
    ttl_days: int = Field(default=90, ge=1, le=365)


class LegalHoldCreate(BaseModel):
    segment_id: str = Field(min_length=36, max_length=36)
    reason: str = Field(min_length=3, max_length=4000)


class LegalHoldRelease(BaseModel):
    reason: str = Field(min_length=3, max_length=4000)




@router.get("/me")
def current_site_user(
    site_id: str,
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
):
    """Return the authenticated site identity; never trust a browser-selected role."""
    _scope(site_id, user)
    return {
        "user_id": user.id,
        "site_id": user.site_id,
        "email": user.email,
        "display_name": user.display_name,
        "role": user.role,
        "expires_at": user.expires_at,
    }

def _capacity_history(db: Session, site_id: str, limit: int) -> list[dict]:
    rows = db.scalars(select(SiteCapacitySnapshot).where(
        SiteCapacitySnapshot.site_id == site_id
    ).order_by(SiteCapacitySnapshot.sampled_at.desc()).limit(limit)).all()
    return [{
        "sampled_at": row.sampled_at, "volume_total_bytes": row.volume_total_bytes,
        "volume_used_bytes": row.volume_used_bytes, "volume_free_bytes": row.volume_free_bytes,
        "indexed_recording_bytes": row.indexed_recording_bytes,
        "reserved_bytes": row.reserved_bytes, "quota_bytes": row.quota_bytes,
        "quota_enabled": row.quota_enabled,
    } for row in reversed(rows)]


@router.get("/capacity-history")
def site_capacity_history(
    site_id: str,
    limit: int = Query(default=30, ge=1, le=500),
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    return {"site_id": site_id, "snapshots": _capacity_history(db, site_id, limit)}


@router.get("/storage")
def admin_storage_dashboard(
    site_id: str,
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    settings = get_settings()
    ensure_recordings_storage_ready(settings)
    if not os.path.isdir(settings.recordings_dir):
        raise HTTPException(status_code=503, detail="recordings_directory_unavailable")
    usage = shutil.disk_usage(settings.recordings_dir)
    policy = db.get(SiteStoragePolicy, site_id)
    now = datetime.now(timezone.utc)
    reserved = int(db.scalar(select(func.coalesce(func.sum(
        StorageQuotaReservation.reserved_bytes
    ), 0)).where(
        StorageQuotaReservation.site_id == site_id,
        StorageQuotaReservation.status == "ACTIVE",
        StorageQuotaReservation.expires_at > now,
    )) or 0)
    counts = db.execute(
        select(RecordingSegment.status, func.count(RecordingSegment.id),
               func.coalesce(func.sum(RecordingSegment.size_bytes), 0))
        .where(RecordingSegment.site_id == site_id)
        .group_by(RecordingSegment.status)
    ).all()
    return {
        "site_id": site_id,
        "volume": {"total_bytes": usage.total, "used_bytes": usage.used, "free_bytes": usage.free,
                   "minimum_free_bytes": settings.min_recordings_free_bytes},
        "site_quota": quota_state(site_storage_usage(db, site_id), policy, reserved),
        "recordings_by_status": [
            {"status": status, "count": count, "size_bytes": int(size or 0)}
            for status, count, size in counts
        ],
        "capacity_history": {"available": True, "snapshots": _capacity_history(db, site_id, 30)},
        "sampled_at": now.isoformat(),
    }


@router.put("/storage-policy")
def update_storage_policy(
    site_id: str,
    payload: StoragePolicyUpdate,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    if payload.warning_percent >= payload.critical_percent:
        raise HTTPException(status_code=422, detail="warning_must_be_less_than_critical")
    row = db.scalar(select(SiteStoragePolicy).where(
        SiteStoragePolicy.site_id == site_id
    ).with_for_update())
    action = "UPDATED" if row else "CREATED"
    if row is None:
        row = SiteStoragePolicy(site_id=site_id, quota_bytes=payload.quota_bytes)
        db.add(row)
    row.quota_bytes = payload.quota_bytes
    row.warning_percent = payload.warning_percent
    row.critical_percent = payload.critical_percent
    row.enabled = payload.enabled
    db.add(SiteStoragePolicyAudit(
        site_id=site_id, action=action, quota_bytes=payload.quota_bytes,
        warning_percent=payload.warning_percent, critical_percent=payload.critical_percent,
        enabled=payload.enabled, actor=user.id,
    ))
    _audit(db, user, "STORAGE_POLICY_" + action, "storage_policy", site_id,
           payload.model_dump())
    db.commit()
    return {"site_id": site_id, "action": action, **payload.model_dump()}


@router.get("/retention-policies")
def list_retention_policies(
    site_id: str,
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    rows = db.scalars(select(SiteEventRetentionPolicy).where(
        SiteEventRetentionPolicy.site_id == site_id
    ).order_by(SiteEventRetentionPolicy.event_type, SiteEventRetentionPolicy.severity)).all()
    return {"site_id": site_id, "policies": [
        {"event_type": row.event_type, "severity": row.severity,
         "retention_days": row.retention_days, "updated_at": row.updated_at}
        for row in rows
    ]}


@router.put("/retention-policies")
def upsert_retention_policy(
    site_id: str,
    payload: EventRetentionPolicyUpdate,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    row = db.scalar(select(SiteEventRetentionPolicy).where(
        SiteEventRetentionPolicy.site_id == site_id,
        SiteEventRetentionPolicy.event_type == payload.event_type,
        SiteEventRetentionPolicy.severity == payload.severity,
    ).with_for_update())
    action = "UPDATED" if row else "CREATED"
    if row is None:
        row = SiteEventRetentionPolicy(
            site_id=site_id, event_type=payload.event_type,
            severity=payload.severity, retention_days=payload.retention_days,
        )
        db.add(row)
    else:
        row.retention_days = payload.retention_days
    db.add(SiteEventRetentionPolicyAudit(
        site_id=site_id, event_type=payload.event_type, severity=payload.severity,
        retention_days=payload.retention_days, actor=user.id,
    ))
    recomputation = None
    if payload.recompute_existing:
        # Persist the policy before resolving deadlines for matching historical events.
        db.commit()
        recomputation = recompute_linked_retention(
            db,
            site_id=site_id,
            event_type=payload.event_type,
            severity=payload.severity,
            limit=payload.recompute_limit,
        )
    _audit(db, user, "RETENTION_POLICY_" + action, "retention_policy",
           details={
               **payload.model_dump(),
               "recompute_result": recomputation,
           })
    db.commit()
    return {
        "site_id": site_id,
        "action": action,
        **payload.model_dump(),
        "recompute_result": recomputation,
        "retention_scope": "all_linked_events_recomputed" if recomputation else "future_links_only",
    }


@router.get("/recordings")
def list_site_recordings(
    site_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    status: str | None = None,
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    active_hold = exists(select(RecordingLegalHold.id).where(
        RecordingLegalHold.segment_id == RecordingSegment.id,
        RecordingLegalHold.released_at.is_(None),
    ))
    query = select(RecordingSegment, active_hold.label("has_active_legal_hold")).where(
        RecordingSegment.site_id == site_id
    )
    if status:
        if status not in {"READY", "PROTECTED", "DELETE_PENDING", "TRASHED", "DELETED", "MISSING"}:
            raise HTTPException(status_code=422, detail="invalid_recording_status")
        query = query.where(RecordingSegment.status == status)
    rows = db.execute(query.order_by(RecordingSegment.started_at.desc()).offset(offset).limit(limit)).all()
    total_query = select(func.count(RecordingSegment.id)).where(RecordingSegment.site_id == site_id)
    if status:
        total_query = total_query.where(RecordingSegment.status == status)
    total = db.scalar(total_query) or 0
    return {"site_id": site_id, "total": total, "limit": limit, "offset": offset,
            "recordings": [{
                "segment_id": seg.id, "device_id": seg.device_id,
                "started_at": seg.started_at, "ended_at": seg.ended_at,
                "size_bytes": seg.size_bytes, "sha256": seg.sha256, "codec": seg.codec,
                "status": seg.status, "protected": seg.protected,
                "retention_until": seg.retention_until,
                "integrity_status": seg.integrity_status,
                "has_active_legal_hold": bool(held),
            } for seg, held in rows]}



@router.get("/events")
def list_site_events(
    site_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    severity: str | None = Query(default=None, pattern="^(info|low|medium|high|critical)$"),
    event_type: str | None = Query(default=None, min_length=1, max_length=64),
    from_at: datetime | None = None,
    to_at: datetime | None = None,
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    """Read a site-scoped event timeline and its linked recording metadata."""
    _scope(site_id, user)
    if from_at is not None and to_at is not None and from_at > to_at:
        raise HTTPException(status_code=422, detail="from_at_after_to_at")
    filters = [Event.site_id == site_id]
    if severity:
        filters.append(Event.severity == severity)
    if event_type:
        filters.append(Event.event_type == event_type)
    if from_at is not None:
        filters.append(Event.started_at >= from_at)
    if to_at is not None:
        filters.append(Event.started_at <= to_at)
    total = db.scalar(select(func.count(Event.id)).where(*filters)) or 0
    events = db.scalars(
        select(Event).where(*filters)
        .order_by(Event.started_at.desc(), Event.id.desc())
        .offset(offset).limit(limit)
    ).all()
    event_ids = [event.id for event in events]
    linked: dict[str, list[dict]] = {event_id: [] for event_id in event_ids}
    if event_ids:
        links = db.execute(
            select(EventRecordingSegment.event_id, RecordingSegment)
            .join(RecordingSegment, RecordingSegment.id == EventRecordingSegment.segment_id)
            .where(EventRecordingSegment.event_id.in_(event_ids), RecordingSegment.site_id == site_id)
            .order_by(RecordingSegment.started_at)
        ).all()
        for event_id, segment in links:
            linked[event_id].append({
                "segment_id": segment.id, "started_at": segment.started_at,
                "ended_at": segment.ended_at, "size_bytes": segment.size_bytes,
                "status": segment.status, "integrity_status": segment.integrity_status,
            })
    items = []
    for event in events:
        metadata = event.metadata_json if isinstance(event.metadata_json, dict) else {}
        summary = metadata.get("summary")
        items.append({
            "event_id": event.id, "device_id": event.device_id,
            "event_type": event.event_type, "severity": event.severity,
            "confidence": event.confidence, "started_at": event.started_at,
            "ended_at": event.ended_at,
            "summary": summary[:240] if isinstance(summary, str) else None,
            "recording_segments": linked[event.id],
        })
    return {"site_id": site_id, "total": total, "limit": limit, "offset": offset, "events": items}


@router.get("/retention/preview")
def site_retention_preview(
    site_id: str,
    limit: int = Query(default=500, ge=1, le=2000),
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    settings = get_settings()
    ensure_recordings_storage_ready(settings)
    now = datetime.now(timezone.utc)
    active_hold = exists(select(RecordingLegalHold.id).where(
        RecordingLegalHold.segment_id == RecordingSegment.id,
        RecordingLegalHold.released_at.is_(None),
    ))
    rows = db.scalars(select(RecordingSegment).where(
        RecordingSegment.site_id == site_id,
        RecordingSegment.status == "READY",
        RecordingSegment.protected.is_(False),
        RecordingSegment.retention_until.is_not(None),
        RecordingSegment.retention_until <= now,
        ~active_hold,
    ).order_by(RecordingSegment.retention_until).limit(limit)).all()
    root = Path(settings.recordings_dir)
    items = []
    for segment in rows:
        try:
            path = _safe_path(root, segment.relative_path)
            safe, exists_on_disk = True, path.is_file()
        except ValueError:
            safe, exists_on_disk = False, False
        items.append({
            "segment_id": segment.id, "device_id": segment.device_id,
            "size_bytes": segment.size_bytes, "retention_until": segment.retention_until,
            "file_exists": exists_on_disk, "path_safe": safe,
        })
    return {"site_id": site_id, "mode": "preview_only", "automatic_deletion_enabled": False,
            "candidate_count": len(items), "candidate_bytes": sum(x["size_bytes"] for x in items),
            "candidates": items}


@router.get("/legal-holds")
def list_legal_holds(
    site_id: str,
    active_only: bool = True,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    query = select(RecordingLegalHold).where(RecordingLegalHold.site_id == site_id)
    if active_only:
        query = query.where(RecordingLegalHold.released_at.is_(None))
    rows = db.scalars(query.order_by(RecordingLegalHold.placed_at.desc()).offset(offset).limit(limit)).all()
    return {"site_id": site_id, "legal_holds": [{
        "hold_id": h.id, "segment_id": h.segment_id, "device_id": h.device_id,
        "reason": h.reason, "placed_by": h.placed_by, "placed_at": h.placed_at,
        "released_at": h.released_at, "released_by": h.released_by,
        "release_reason": h.release_reason,
    } for h in rows]}


@router.post("/legal-holds", status_code=201)
def create_legal_hold(
    site_id: str,
    payload: LegalHoldCreate,
    user: SiteUser = Depends(require_site_roles(*WRITE_ROLES)),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    segment = db.scalar(select(RecordingSegment).where(
        RecordingSegment.id == payload.segment_id, RecordingSegment.site_id == site_id
    ))
    if segment is None:
        raise HTTPException(status_code=404, detail="recording_segment_not_found")
    try:
        hold = place_hold(db, segment_id=segment.id, actor=user.id, reason=payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    _audit(db, user, "LEGAL_HOLD_PLACED", "legal_hold", hold.id, {"segment_id": segment.id})
    db.commit()
    return {"hold_id": hold.id, "segment_id": segment.id, "active": hold.released_at is None}


@router.post("/legal-holds/{hold_id}/release")
def release_legal_hold(
    site_id: str,
    hold_id: str,
    payload: LegalHoldRelease,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    hold_row = db.scalar(select(RecordingLegalHold).where(
        RecordingLegalHold.id == hold_id, RecordingLegalHold.site_id == site_id
    ))
    if hold_row is None:
        raise HTTPException(status_code=404, detail="legal_hold_not_found")
    try:
        hold = release_hold(db, hold_id=hold_id, actor=user.id, reason=payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    _audit(db, user, "LEGAL_HOLD_RELEASED", "legal_hold", hold.id,
           {"segment_id": hold.segment_id})
    db.commit()
    return {"hold_id": hold.id, "active": False, "released_by": hold.released_by,
            "released_at": hold.released_at}


@router.post("/users", status_code=201)
def create_site_user_api(
    site_id: str,
    payload: SiteUserCreate,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    email = payload.email.strip().lower()
    display_name = payload.display_name.strip()
    if "@" not in email:
        raise HTTPException(status_code=422, detail="valid_email_required")
    if not display_name:
        raise HTTPException(status_code=422, detail="display_name_required")
    if db.scalar(select(SiteUser.id).where(
        SiteUser.site_id == site_id, SiteUser.email == email
    )):
        raise HTTPException(status_code=409, detail="site_user_email_already_exists")
    raw_token = issue_token()
    target = SiteUser(
        site_id=site_id, email=email, display_name=display_name,
        role=payload.role, token_hash=token_digest(raw_token),
        expires_at=datetime.now(timezone.utc) + timedelta(days=payload.ttl_days),
        created_by=user.id,
    )
    db.add(target)
    try:
        db.flush()
        _audit(db, user, "SITE_USER_CREATED", "site_user", target.id,
               {"email": email, "role": payload.role, "ttl_days": payload.ttl_days})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="site_user_email_already_exists") from exc
    return {"user_id": target.id, "site_id": site_id, "email": email,
            "display_name": target.display_name, "role": target.role,
            "expires_at": target.expires_at, "access_token": raw_token}


@router.get("/users")
def list_site_users(
    site_id: str,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    rows = db.scalars(select(SiteUser).where(SiteUser.site_id == site_id).order_by(SiteUser.created_at)).all()
    return {"site_id": site_id, "users": [{
        "user_id": u.id, "email": u.email, "display_name": u.display_name,
        "role": u.role, "revoked": u.revoked, "expires_at": u.expires_at,
        "created_at": u.created_at,
    } for u in rows]}


@router.post("/users/{target_user_id}/revoke")
def revoke_site_user(
    site_id: str,
    target_user_id: str,
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    target = db.scalar(select(SiteUser).where(
        SiteUser.id == target_user_id, SiteUser.site_id == site_id
    ).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="site_user_not_found")
    if target.id == user.id:
        raise HTTPException(status_code=409, detail="cannot_revoke_current_identity")
    if not target.revoked:
        target.revoked = True
        _audit(db, user, "SITE_USER_REVOKED", "site_user", target.id, {"role": target.role})
        db.commit()
    return {"user_id": target.id, "revoked": target.revoked}



@router.get("/buffered-recordings")
def buffered_recordings(
    site_id: str,
    user: SiteUser = Depends(require_site_roles(*READ_ROLES)),
    db: Session = Depends(get_db),
):
    """Summarises what the rolling buffer is holding, per device.

    The buffer lives on the phone, so this reflects what has actually reached Edge. It answers the
    two questions an operator has: how much is protected because something was detected, and how
    much is ordinary footage that will be overwritten.
    """
    _scope(site_id, user)
    now = datetime.now(timezone.utc)

    active_hold = exists(select(RecordingLegalHold.id).where(
        RecordingLegalHold.segment_id == RecordingSegment.id,
        RecordingLegalHold.released_at.is_(None),
    ))
    rows = db.execute(
        select(RecordingSegment, active_hold.label("held"))
        .where(RecordingSegment.site_id == site_id)
        .order_by(RecordingSegment.started_at.desc())
        .limit(BUFFER_SAMPLE_LIMIT)
    ).all()

    # An event pins the footage around it. A segment counts as protected when any event window
    # overlaps it, which is the same rule the device applies when deciding what to overwrite.
    windows = db.scalars(
        select(Event).where(Event.site_id == site_id).order_by(Event.started_at.desc())
        .limit(BUFFER_EVENT_LOOKBACK)
    ).all()
    event_times = [_as_utc(event.started_at) for event in windows if event.started_at is not None]

    protected = []
    ordinary = []
    for segment, held in rows:
        started = _as_utc(segment.started_at)
        near_event = any(
            abs((event_at - started).total_seconds()) <= BUFFER_PROTECT_SECONDS
            for event_at in event_times
        )
        entry = {
            "segment_id": segment.id,
            "device_id": segment.device_id,
            "started_at": started.isoformat() if started else None,
            "size_bytes": segment.size_bytes,
            "status": segment.status,
            "legal_hold": bool(held),
            "near_event": near_event,
        }
        (protected if (near_event or held or segment.protected) else ordinary).append(entry)

    return {
        "site_id": site_id,
        "sampled_segments": len(rows),
        "protected": {
            "count": len(protected),
            "bytes": sum(item["size_bytes"] for item in protected),
            "segments": protected[:BUFFER_SAMPLE_LIMIT],
        },
        "ordinary": {
            "count": len(ordinary),
            "bytes": sum(item["size_bytes"] for item in ordinary),
            "note": "普通录像会在近期窗口之后被覆盖",
        },
        "sampled_at": now.isoformat(),
    }


@router.get("/recording-audit")
def list_recording_audit(
    site_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    rows = db.scalars(select(RecordingRetentionAudit).where(
        RecordingRetentionAudit.site_id == site_id
    ).order_by(RecordingRetentionAudit.id.desc()).offset(offset).limit(limit)).all()
    return {"site_id": site_id, "entries": [{
        "id": row.id, "segment_id": row.segment_id, "device_id": row.device_id,
        "action": row.action, "original_path": row.original_path,
        "trash_path": row.trash_path, "details": row.details, "created_at": row.created_at,
    } for row in rows]}


@router.get("/audit")
def list_site_admin_audit(
    site_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    before_id: int | None = Query(default=None, ge=1),
    user: SiteUser = Depends(require_site_roles("site_admin")),
    db: Session = Depends(get_db),
):
    _scope(site_id, user)
    query = select(SiteAdminAuditEvent).where(SiteAdminAuditEvent.site_id == site_id)
    if before_id is not None:
        query = query.where(SiteAdminAuditEvent.id < before_id)
    rows = db.scalars(query.order_by(SiteAdminAuditEvent.id.desc()).limit(limit)).all()
    return {"site_id": site_id, "audit_events": [{
        "id": e.id, "actor_user_id": e.actor_user_id, "actor_role": e.actor_role,
        "action": e.action, "resource_type": e.resource_type,
        "resource_id": e.resource_id, "details": e.details, "created_at": e.created_at,
    } for e in rows], "next_before_id": rows[-1].id if len(rows) == limit else None}
