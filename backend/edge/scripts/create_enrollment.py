"""Creates an enrollment grant and prints its one-time code.

Mirrors what an operator would run to enroll a device. The code is printed once; only its
salted digest is stored.
"""
import argparse
import secrets
from datetime import datetime, timedelta, timezone

from aegis_edge.db import SessionLocal
from aegis_edge.models import EnrollmentGrant
from aegis_edge.routers.devices import enrollment_digest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--site-id", required=True)
    parser.add_argument("--ttl-hours", type=int, default=24)
    args = parser.parse_args()

    code = secrets.token_urlsafe(24)
    with SessionLocal.begin() as db:
        db.add(
            EnrollmentGrant(
                site_id=args.site_id,
                code_hash=enrollment_digest(code),
                expires_at=datetime.now(timezone.utc) + timedelta(hours=args.ttl_hours),
            )
        )
    print(code)


if __name__ == "__main__":
    main()
