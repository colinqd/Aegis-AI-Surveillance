from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from aegis_edge.models import RecordingSegment, SiteStoragePolicy, StorageQuotaReservation

STATUSES=("READY","PROTECTED","DELETE_PENDING","TRASHED","MISSING")
def now_utc(): return datetime.now(timezone.utc)
def is_expired(expires_at, now):
    if expires_at.tzinfo is None: expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= now

def usage(db, site_id, segment_id, now):
    used=int(db.scalar(select(func.coalesce(func.sum(RecordingSegment.size_bytes),0)).where(
        RecordingSegment.site_id==site_id,RecordingSegment.status.in_(STATUSES),
        RecordingSegment.id!=segment_id)) or 0)
    held=int(db.scalar(select(func.coalesce(func.sum(StorageQuotaReservation.reserved_bytes),0)).where(
        StorageQuotaReservation.site_id==site_id,StorageQuotaReservation.status=="ACTIVE",
        StorageQuotaReservation.expires_at>now,StorageQuotaReservation.segment_id!=segment_id)) or 0)
    return used,held

def reserve_quota(db:Session,site_id:str,device_id:str,segment_id:str,expected_bytes:int,ttl_seconds:int=7200)->bool:
    if expected_bytes<=0: raise ValueError("expected_bytes_must_be_positive")
    now=now_utc()
    policy=db.scalar(select(SiteStoragePolicy).where(SiteStoragePolicy.site_id==site_id).with_for_update())
    if policy is None or not policy.enabled:
        stale = db.get(StorageQuotaReservation, segment_id)
        if stale is not None and stale.status == "ACTIVE":
            stale.status = "RELEASED"; stale.released_at = now; stale.updated_at = now
            db.commit()
        return False
    db.execute(update(StorageQuotaReservation).where(
        StorageQuotaReservation.site_id==site_id,StorageQuotaReservation.status=="ACTIVE",
        StorageQuotaReservation.expires_at<=now).values(status="EXPIRED",released_at=now,updated_at=now))
    row=db.get(StorageQuotaReservation,segment_id)
    if row:
        if row.site_id!=site_id or row.device_id!=device_id or row.status=="COMMITTED":
            db.rollback();raise HTTPException(409,"quota_reservation_conflict")
        row.reserved_bytes=expected_bytes;row.actual_bytes=None;row.status="ACTIVE"
        row.expires_at=now+timedelta(seconds=ttl_seconds);row.updated_at=now
        row.released_at=None;row.committed_at=None
    else:
        db.add(StorageQuotaReservation(segment_id=segment_id,site_id=site_id,device_id=device_id,
            reserved_bytes=expected_bytes,status="ACTIVE",expires_at=now+timedelta(seconds=ttl_seconds)))
    used,held=usage(db,site_id,segment_id,now)
    if used+held+expected_bytes>policy.quota_bytes:
        db.rollback();raise HTTPException(507,detail={"code":"site_storage_quota_exceeded",
            "quota_bytes":policy.quota_bytes,"used_bytes":used,"reserved_bytes":held,"requested_bytes":expected_bytes})
    db.commit();return True

def adjust_reservation(db:Session,site_id:str,device_id:str,segment_id:str,actual_bytes:int):
    now=now_utc()
    policy=db.scalar(select(SiteStoragePolicy).where(SiteStoragePolicy.site_id==site_id).with_for_update())
    row=db.get(StorageQuotaReservation,segment_id)
    if policy is None or not policy.enabled:
        if row and row.status == "ACTIVE":
            row.reserved_bytes = actual_bytes
            row.expires_at = now + timedelta(hours=2)
            row.updated_at = now
            db.commit()
        return
    if not row or row.site_id!=site_id or row.device_id!=device_id or row.status!="ACTIVE" or is_expired(row.expires_at,now):
        db.rollback();raise HTTPException(409,"quota_reservation_missing_or_expired")
    used,held=usage(db,site_id,segment_id,now)
    if used+held+actual_bytes>policy.quota_bytes:
        db.rollback();raise HTTPException(507,detail={"code":"site_storage_quota_exceeded_after_stream",
            "quota_bytes":policy.quota_bytes,"used_bytes":used,"reserved_bytes":held,"actual_bytes":actual_bytes})
    row.reserved_bytes=actual_bytes;row.expires_at=now+timedelta(hours=2);row.updated_at=now;db.commit()

def renew_reservation(db:Session,segment_id:str):
    now=now_utc()
    row=db.get(StorageQuotaReservation,segment_id)
    if not row or row.status!="ACTIVE":
        raise HTTPException(409,"quota_reservation_not_active")
    if is_expired(row.expires_at,now):
        row.status="EXPIRED";row.released_at=now;row.updated_at=now;db.commit()
        raise HTTPException(409,"quota_reservation_lease_expired")
    row.expires_at=now+timedelta(hours=2);row.updated_at=now;db.commit()

def release_reservation(db:Session,segment_id:str):
    try:
        row=db.get(StorageQuotaReservation,segment_id)
        if row and row.status=="ACTIVE":
            now=now_utc();row.status="RELEASED";row.released_at=now;row.updated_at=now;db.commit()
    except Exception: db.rollback()

def cleanup_expired_reservations(db:Session,now:datetime|None=None,limit:int=1000)->int:
    if not 1<=limit<=10000: raise ValueError("limit_must_be_between_1_and_10000")
    current=now or now_utc()
    rows=db.scalars(select(StorageQuotaReservation).where(StorageQuotaReservation.status=="ACTIVE",
        StorageQuotaReservation.expires_at<=current).order_by(StorageQuotaReservation.expires_at).limit(limit)).all()
    for row in rows: row.status="EXPIRED";row.released_at=current;row.updated_at=current
    db.commit();return len(rows)
