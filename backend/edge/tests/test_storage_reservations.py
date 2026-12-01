from datetime import datetime,timedelta,timezone
from uuid import uuid4
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from aegis_edge.db import Base
from aegis_edge.models import SiteStoragePolicy,StorageQuotaReservation
from aegis_edge.storage_reservations import reserve_quota,adjust_reservation,cleanup_expired_reservations,release_reservation,renew_reservation

def setup_db():
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine);return engine,Session(engine,expire_on_commit=False)

def test_active_reservations_count_toward_site_quota():
    engine,db=setup_db()
    try:
        site,device=str(uuid4()),str(uuid4())
        db.add(SiteStoragePolicy(site_id=site,quota_bytes=1000,warning_percent=80,critical_percent=90,enabled=True));db.commit()
        reserve_quota(db,site,device,str(uuid4()),600)
        with pytest.raises(HTTPException) as err: reserve_quota(db,site,device,str(uuid4()),500)
        assert err.value.status_code==507
        assert sum(x.reserved_bytes for x in db.query(StorageQuotaReservation).filter_by(site_id=site,status="ACTIVE"))==600
    finally: db.close();engine.dispose()

def test_same_segment_retry_is_idempotent_and_release():
    engine,db=setup_db()
    try:
        site,device,seg=str(uuid4()),str(uuid4()),str(uuid4())
        db.add(SiteStoragePolicy(site_id=site,quota_bytes=1000,warning_percent=80,critical_percent=90,enabled=True));db.commit()
        reserve_quota(db,site,device,seg,500);reserve_quota(db,site,device,seg,450)
        assert db.get(StorageQuotaReservation,seg).reserved_bytes==450
        release_reservation(db,seg);assert db.get(StorageQuotaReservation,seg).status=="RELEASED"
    finally: db.close();engine.dispose()

def test_expired_reservation_reclamation():
    engine,db=setup_db()
    try:
        seg=str(uuid4());now=datetime.now(timezone.utc)
        db.add(StorageQuotaReservation(segment_id=seg,site_id=str(uuid4()),device_id=str(uuid4()),
            reserved_bytes=8,status="ACTIVE",expires_at=now-timedelta(seconds=1)));db.commit()
        assert cleanup_expired_reservations(db,now)==1
        assert db.get(StorageQuotaReservation,seg).status=="EXPIRED"
    finally: db.close();engine.dispose()


def test_expired_lease_cannot_be_renewed():
    engine,db=setup_db()
    try:
        seg=str(uuid4());now=datetime.now(timezone.utc)
        db.add(StorageQuotaReservation(segment_id=seg,site_id=str(uuid4()),device_id=str(uuid4()),
            reserved_bytes=8,status="ACTIVE",expires_at=now-timedelta(seconds=1)));db.commit()
        with pytest.raises(HTTPException) as err:
            renew_reservation(db,seg)
        assert err.value.status_code==409
        assert db.get(StorageQuotaReservation,seg).status=="EXPIRED"
    finally: db.close();engine.dispose()


def test_actual_bytes_are_reconciled_against_other_reservations():
    engine,db=setup_db()
    try:
        site,device=str(uuid4()),str(uuid4())
        db.add(SiteStoragePolicy(site_id=site,quota_bytes=1000,warning_percent=80,critical_percent=90,enabled=True));db.commit()
        seg_a,seg_b=str(uuid4()),str(uuid4())
        reserve_quota(db,site,device,seg_a,400)
        reserve_quota(db,site,device,seg_b,500)
        with pytest.raises(HTTPException) as err:
            adjust_reservation(db,site,device,seg_a,600)
        assert err.value.status_code==507
        assert db.get(StorageQuotaReservation,seg_a).reserved_bytes==400
        adjust_reservation(db,site,device,seg_a,300)
        assert db.get(StorageQuotaReservation,seg_a).reserved_bytes==300
    finally: db.close();engine.dispose()
