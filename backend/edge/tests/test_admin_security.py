import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from pydantic import SecretStr
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("AEGIS_TOKEN_PEPPER", "test-pepper-with-at-least-32-characters")

from aegis_edge.db import Base
from aegis_edge.models import SiteUser
from aegis_edge import security


def test_site_user_token_authentication_expiry_and_revocation(monkeypatch):
    monkeypatch.setattr(security, "get_settings", lambda: type(
        "Settings", (), {"token_pepper": SecretStr("test-pepper-with-at-least-32-characters")}
    )())
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    token = security.issue_token()
    user_id = str(uuid4())
    try:
        with factory() as db:
            user = SiteUser(
                id=user_id, site_id=str(uuid4()), email="admin@example.test",
                display_name="Admin", role="site_admin",
                token_hash=security.token_digest(token),
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            )
            db.add(user)
            db.commit()
            assert security.authenticate_site_user(
                authorization=f"Bearer {token}", x_site_user_id=user_id, db=db
            ).id == user_id
            user.revoked = True
            db.commit()
            with pytest.raises(HTTPException) as error:
                security.authenticate_site_user(
                    authorization=f"Bearer {token}", x_site_user_id=user_id, db=db
                )
            assert error.value.status_code == 401
    finally:
        engine.dispose()


def test_site_user_authentication_rejects_missing_identity():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    try:
        with factory() as db:
            with pytest.raises(HTTPException) as error:
                security.authenticate_site_user(authorization=None, x_site_user_id=None, db=db)
            assert error.value.status_code == 401
    finally:
        engine.dispose()
