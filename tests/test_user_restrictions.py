"""
Tests for timed user suspension (with days + reason + auto-expiry),
indefinite user bans (until admin review/restore), and immediate active-session kick-out.
"""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.rate_limit import rate_limiter
from app.core.security import hash_password
from app.db.models import User
from app.db.session import Base, SessionLocal, engine
from app.main import app


@pytest.fixture(autouse=True)
def reset_db_and_limits():
    rate_limiter.reset()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    rate_limiter.reset()


def _create_user(*, email: str, password: str, role: str = "user") -> User:
    db = SessionLocal()
    try:
        u = User(
            email=email.lower(),
            password_hash=hash_password(password),
            display_name=email.split("@")[0],
            role=role,
            is_active=True,
            account_status="active",
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        return u
    finally:
        db.close()


def test_suspend_user_kicks_active_session_and_auto_restores_after_expiry():
    _create_user(email="admin@quizclash.com", password="AdminPassword123!", role="admin")
    student = _create_user(email="student@quizclash.com", password="StudentPassword123!", role="user")

    with TestClient(app) as admin_client, TestClient(app) as user_client:
        assert admin_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@quizclash.com", "password": "AdminPassword123!"},
        ).status_code == 200
        assert user_client.post(
            "/api/v1/auth/login",
            json={"email": "student@quizclash.com", "password": "StudentPassword123!"},
        ).status_code == 200
        assert user_client.get("/api/v1/auth/me").status_code == 200

        # Admin suspends active user for 5 days with reason
        susp_res = admin_client.post(
            f"/api/v1/admin/users/{student.id}/suspend",
            json={"days": 5, "reason": "Automated quiz spam"},
        )
        assert susp_res.status_code == 200
        body = susp_res.json()
        assert body["account_status"] == "suspended"
        assert body["is_active"] is False
        assert body["restriction_days"] == 5
        assert body["restriction_reason"] == "Automated quiz spam"
        assert body["suspended_until"] is not None

        # Active user is immediately rejected on /auth/me with structured restriction info
        me_res = user_client.get("/api/v1/auth/me")
        assert me_res.status_code == 403
        detail = me_res.json()["detail"]
        assert detail["code"] == "ACCOUNT_SUSPENDED"
        assert detail["restriction"]["status"] == "suspended"
        assert detail["restriction"]["reason"] == "Automated quiz spam"
        assert detail["restriction"]["days"] == 5
        assert detail["restriction"]["remaining_days"] == 5

        # Login attempt while suspended also returns structured 403
        login_res = user_client.post(
            "/api/v1/auth/login",
            json={"email": "student@quizclash.com", "password": "StudentPassword123!"},
        )
        assert login_res.status_code == 403
        assert login_res.json()["detail"]["code"] == "ACCOUNT_SUSPENDED"

        # Simulate suspension expiry in DB -> user automatically unlocks on login!
        db = SessionLocal()
        try:
            u = db.query(User).filter(User.id == student.id).first()
            assert u is not None
            u.suspended_until = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()
        finally:
            db.close()

        retry_login = user_client.post(
            "/api/v1/auth/login",
            json={"email": "student@quizclash.com", "password": "StudentPassword123!"},
        )
        assert retry_login.status_code == 200
        assert retry_login.json()["account_status"] == "active"
        assert retry_login.json()["is_active"] is True


def test_ban_user_requires_admin_review_restore():
    _create_user(email="admin@quizclash.com", password="AdminPassword123!", role="admin")
    student = _create_user(email="banned@quizclash.com", password="StudentPassword123!", role="user")

    with TestClient(app) as admin_client, TestClient(app) as user_client:
        assert admin_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@quizclash.com", "password": "AdminPassword123!"},
        ).status_code == 200
        assert user_client.post(
            "/api/v1/auth/login",
            json={"email": "banned@quizclash.com", "password": "StudentPassword123!"},
        ).status_code == 200

        ban_res = admin_client.post(
            f"/api/v1/admin/users/{student.id}/ban",
            json={"reason": "Fake payment slip uploads"},
        )
        assert ban_res.status_code == 200
        assert ban_res.json()["account_status"] == "banned"
        assert ban_res.json()["suspended_until"] is None

        # Active user kicked out immediately with ACCOUNT_BANNED
        me_res = user_client.get("/api/v1/auth/me")
        assert me_res.status_code == 403
        detail = me_res.json()["detail"]
        assert detail["code"] == "ACCOUNT_BANNED"
        assert detail["restriction"]["status"] == "banned"
        assert detail["restriction"]["reason"] == "Fake payment slip uploads"

        # Admin restores user after review
        restore_res = admin_client.post(f"/api/v1/admin/users/{student.id}/restore")
        assert restore_res.status_code == 200
        assert restore_res.json()["account_status"] == "active"
        assert restore_res.json()["is_active"] is True
        assert restore_res.json()["restriction_reason"] is None

        # User can log in again cleanly
        assert user_client.post(
            "/api/v1/auth/login",
            json={"email": "banned@quizclash.com", "password": "StudentPassword123!"},
        ).status_code == 200
