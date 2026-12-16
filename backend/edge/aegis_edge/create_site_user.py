"""Provision a site-scoped API identity; the raw token is shown only once."""
import argparse
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from sqlalchemy.exc import IntegrityError
from aegis_edge.db import SessionLocal
from aegis_edge.models import SiteUser
from aegis_edge.security import issue_token, token_digest


def create_site_user(*, site_id: str, email: str, display_name: str, role: str,
                     ttl_days: int = 90) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,35}", site_id):
        raise ValueError("site_id_must_be_1_to_36_safe_characters")
    if role not in {"site_admin", "operator", "viewer"}:
        raise ValueError("invalid_site_role")
    if not email or len(email) > 254 or "@" not in email:
        raise ValueError("valid_email_required")
    if not display_name.strip() or len(display_name) > 160:
        raise ValueError("display_name_required")
    if not 1 <= ttl_days <= 365:
        raise ValueError("ttl_days_must_be_between_1_and_365")
    token = issue_token()
    user_id = str(uuid.uuid4())
    expires = datetime.now(timezone.utc) + timedelta(days=ttl_days)
    with SessionLocal() as db:
        db.add(SiteUser(id=user_id, site_id=site_id, email=email.strip().lower(),
                        display_name=display_name.strip(), role=role,
                        token_hash=token_digest(token), expires_at=expires))
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise ValueError("site_user_email_already_exists") from exc
    return {"user_id": user_id, "site_id": site_id, "email": email.strip().lower(),
            "role": role, "expires_at": expires.isoformat(), "access_token": token}


def main():
    parser = argparse.ArgumentParser(description="Create a site-scoped Aegis management identity")
    parser.add_argument("--site-id", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--display-name", required=True)
    parser.add_argument("--role", required=True, choices=["site_admin", "operator", "viewer"])
    parser.add_argument("--ttl-days", type=int, default=90)
    args = parser.parse_args()
    try:
        result = create_site_user(site_id=args.site_id, email=args.email,
                                  display_name=args.display_name, role=args.role,
                                  ttl_days=args.ttl_days)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
