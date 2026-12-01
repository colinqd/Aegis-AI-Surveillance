"""Trusted-operator CLI for per-site NAS quota policy.

No HTTP device-token endpoint can change site-wide storage policy.
"""
from __future__ import annotations

import argparse
import json
import uuid

from sqlalchemy import select

from aegis_edge.db import SessionLocal
from aegis_edge.models import SiteStoragePolicy, SiteStoragePolicyAudit


def apply_policy(site_id: str, quota_bytes: int, warning_percent: int,
                 critical_percent: int, enabled: bool, actor: str) -> dict:
    try:
        uuid.UUID(site_id)
    except ValueError as exc:
        raise ValueError("site_id_must_be_uuid") from exc
    if quota_bytes <= 0:
        raise ValueError("quota_bytes_must_be_positive")
    if not 1 <= warning_percent < critical_percent <= 100:
        raise ValueError("thresholds_must_satisfy_1_le_warning_lt_critical_le_100")
    if not actor.strip() or len(actor) > 128:
        raise ValueError("actor_required_and_must_be_at_most_128_characters")

    with SessionLocal() as db:
        policy = db.scalar(
            select(SiteStoragePolicy).where(
                SiteStoragePolicy.site_id == site_id
            ).with_for_update()
        )
        action = "UPDATED" if policy else "CREATED"
        if policy is None:
            policy = SiteStoragePolicy(site_id=site_id, quota_bytes=quota_bytes)
            db.add(policy)
        policy.quota_bytes = quota_bytes
        policy.warning_percent = warning_percent
        policy.critical_percent = critical_percent
        policy.enabled = enabled
        db.add(SiteStoragePolicyAudit(
            site_id=site_id, action=action, quota_bytes=quota_bytes,
            warning_percent=warning_percent, critical_percent=critical_percent,
            enabled=enabled, actor=actor.strip(),
        ))
        db.commit()
        return {
            "site_id": site_id, "quota_bytes": quota_bytes,
            "warning_percent": warning_percent,
            "critical_percent": critical_percent, "enabled": enabled,
            "action": action,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Configure a site-local NAS storage quota")
    parser.add_argument("--site-id", required=True)
    parser.add_argument("--quota-gib", required=True, type=float)
    parser.add_argument("--warning-percent", type=int, default=80)
    parser.add_argument("--critical-percent", type=int, default=90)
    parser.add_argument("--actor", required=True, help="operator identity for the audit trail")
    parser.add_argument("--disable", action="store_true", help="retain policy but stop enforcing its quota")
    args = parser.parse_args()
    if args.quota_gib <= 0:
        raise SystemExit("--quota-gib must be positive")
    quota_bytes = int(args.quota_gib * 1024 ** 3)
    result = apply_policy(
        args.site_id, quota_bytes, args.warning_percent, args.critical_percent,
        not args.disable, args.actor,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
