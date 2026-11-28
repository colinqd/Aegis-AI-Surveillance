"""Append a site storage-capacity sample for the admin dashboard."""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from aegis_edge.config import get_settings
from aegis_edge.db import SessionLocal
from aegis_edge.models import SiteCapacitySnapshot, SiteStoragePolicy, StorageQuotaReservation
from aegis_edge.routers.storage import ensure_recordings_storage_ready, site_storage_usage


def capture_site_capacity(db, site_id: str, sampled_at: datetime | None = None) -> SiteCapacitySnapshot:
    import shutil
    settings = get_settings()
    ensure_recordings_storage_ready(settings)
    if not os.path.isdir(settings.recordings_dir):
        raise RuntimeError("recordings_directory_unavailable")
    volume = shutil.disk_usage(settings.recordings_dir)
    now = sampled_at or datetime.now(timezone.utc)
    policy = db.get(SiteStoragePolicy, site_id)
    reserved = int(db.scalar(select(func.coalesce(func.sum(
        StorageQuotaReservation.reserved_bytes
    ), 0)).where(
        StorageQuotaReservation.site_id == site_id,
        StorageQuotaReservation.status == "ACTIVE",
        StorageQuotaReservation.expires_at > now,
    )) or 0)
    row = SiteCapacitySnapshot(
        site_id=site_id,
        volume_total_bytes=volume.total,
        volume_used_bytes=volume.used,
        volume_free_bytes=volume.free,
        indexed_recording_bytes=site_storage_usage(db, site_id),
        reserved_bytes=reserved,
        quota_bytes=policy.quota_bytes if policy else None,
        quota_enabled=bool(policy.enabled) if policy else False,
        sampled_at=now,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def main():
    parser = argparse.ArgumentParser(description="Capture a site storage-capacity sample")
    parser.add_argument("--site-id", required=True)
    parser.add_argument("--minimum-interval-minutes", type=int, default=15)
    args = parser.parse_args()
    if not 1 <= args.minimum_interval_minutes <= 1440:
        raise SystemExit("--minimum-interval-minutes must be between 1 and 1440")
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        recent = db.scalar(select(SiteCapacitySnapshot).where(
            SiteCapacitySnapshot.site_id == args.site_id,
            SiteCapacitySnapshot.sampled_at >= now - timedelta(minutes=args.minimum_interval_minutes),
        ).order_by(SiteCapacitySnapshot.sampled_at.desc()).limit(1))
        if recent:
            print(json.dumps({"captured": False, "reason": "minimum_interval_not_elapsed",
                              "sampled_at": recent.sampled_at.isoformat()}))
            return
        row = capture_site_capacity(db, args.site_id, now)
        print(json.dumps({"captured": True, "site_id": args.site_id,
                          "snapshot_id": row.id, "sampled_at": row.sampled_at.isoformat()}))


if __name__ == "__main__":
    main()
