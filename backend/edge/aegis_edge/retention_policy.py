"""Site-scoped event retention policy resolution and operator CLI."""
from __future__ import annotations

import argparse
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from aegis_edge.config import get_settings
from aegis_edge.db import SessionLocal
from aegis_edge.models import Event, SiteEventRetentionPolicy, SiteEventRetentionPolicyAudit


def resolve_event_retention_days(db: Session, event: Event) -> int:
    exact = db.scalar(select(SiteEventRetentionPolicy).where(
        SiteEventRetentionPolicy.site_id == event.site_id,
        SiteEventRetentionPolicy.event_type == event.event_type,
        SiteEventRetentionPolicy.severity == event.severity,
    ))
    if exact is None:
        exact = db.scalar(select(SiteEventRetentionPolicy).where(
            SiteEventRetentionPolicy.site_id == event.site_id,
            SiteEventRetentionPolicy.event_type == "*",
            SiteEventRetentionPolicy.severity == event.severity,
        ))
    return exact.retention_days if exact else get_settings().recording_retention_days


def event_retention_deadline(db: Session, event: Event):
    return event.started_at + timedelta(days=resolve_event_retention_days(db, event))


def configure_policy(db: Session, *, site_id: str, event_type: str,
                     severity: str, retention_days: int, actor: str) -> None:
    if not 1 <= retention_days <= 3650:
        raise ValueError("retention_days_must_be_between_1_and_3650")
    if severity not in {"info", "low", "medium", "high", "critical"}:
        raise ValueError("invalid_severity")
    if not event_type or len(event_type) > 64:
        raise ValueError("invalid_event_type")
    if not actor or len(actor) > 128:
        raise ValueError("actor_required")
    row = db.scalar(select(SiteEventRetentionPolicy).where(
        SiteEventRetentionPolicy.site_id == site_id,
        SiteEventRetentionPolicy.event_type == event_type,
        SiteEventRetentionPolicy.severity == severity,
    ).with_for_update())
    if row is None:
        row = SiteEventRetentionPolicy(
            site_id=site_id, event_type=event_type, severity=severity,
            retention_days=retention_days,
        )
        db.add(row)
    else:
        row.retention_days = retention_days
    db.add(SiteEventRetentionPolicyAudit(
        site_id=site_id, event_type=event_type, severity=severity,
        retention_days=retention_days, actor=actor,
    ))
    db.commit()


def main():
    parser = argparse.ArgumentParser(description="Configure a site event retention rule")
    parser.add_argument("--site-id", required=True)
    parser.add_argument("--event-type", required=True, help="Exact event type or * for severity-wide fallback")
    parser.add_argument("--severity", required=True, choices=["info", "low", "medium", "high", "critical"])
    parser.add_argument("--retention-days", required=True, type=int)
    parser.add_argument("--actor", required=True)
    args = parser.parse_args()
    with SessionLocal() as db:
        configure_policy(db, site_id=args.site_id, event_type=args.event_type,
                         severity=args.severity, retention_days=args.retention_days,
                         actor=args.actor)
    print("event retention policy saved")


if __name__ == "__main__":
    main()
