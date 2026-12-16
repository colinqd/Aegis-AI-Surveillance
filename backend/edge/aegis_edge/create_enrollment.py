import argparse
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone
from aegis_edge.config import get_settings
from aegis_edge.db import SessionLocal
from aegis_edge.models import EnrollmentGrant


def main() -> None:
    parser = argparse.ArgumentParser(description="Create a one-time Aegis device enrollment grant.")
    parser.add_argument("--site-id", required=True, help="Existing site ID (1-36 letters, digits, hyphens or underscores)")
    parser.add_argument("--ttl-hours", type=int, default=24)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,35}", args.site_id):
        parser.error("--site-id must be 1-36 characters: letters, digits, hyphens or underscores")
    if not 1 <= args.ttl_hours <= 168:
        parser.error("--ttl-hours must be between 1 and 168")

    code = secrets.token_urlsafe(32)
    pepper = get_settings().token_pepper.get_secret_value().encode()
    digest = hmac.new(pepper, code.encode(), hashlib.sha256).hexdigest()
    grant = EnrollmentGrant(
        site_id=args.site_id,
        code_hash=digest,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=args.ttl_hours),
    )
    with SessionLocal.begin() as db:
        db.add(grant)

    # Display only once. Deliver this code to the target device via a secure channel.
    print("Enrollment code (shown once):")
    print(code)


if __name__ == "__main__":
    main()
