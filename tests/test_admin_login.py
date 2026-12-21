"""
Full-stack database & API tests for Login -> Admin Dashboard authentication flow.
Verifies:
- Database User row (role="admin") -> POST /api/v1/auth/login -> HttpOnly cookies -> /api/v1/admin/me & /admin/stats
- Dedicated POST /api/v1/auth/admin-login allows verified active admins and blocks regular users / inactive accounts / bad passwords
"""
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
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


def _create_user(
    *,
    email: str,
    password: str,
    role: str = "user",
    is_active: bool = True,
    verified: bool = True,
) -> User:
    db = SessionLocal()
    try:
        user = User(
            email=email.lower(),
            password_hash=hash_password(password),
            display_name="Test Admin" if role == "admin" else "Test User",
            role=role,
            is_active=is_active,
            email_verified_at=datetime.now(timezone.utc) if verified else None,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    finally:
        db.close()


def test_admin_login_via_standard_login_and_access_admin_endpoints():
    _create_user(email="admin@quizclash.com", password="AdminPassword123!", role="admin")

    with TestClient(app) as client:
        res = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@quizclash.com", "password": "AdminPassword123!"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["email"] == "admin@quizclash.com"
        assert body["role"] == "admin"
        assert settings.ACCESS_COOKIE_NAME in res.cookies
        assert settings.REFRESH_COOKIE_NAME in res.cookies

        me_res = client.get("/api/v1/admin/me")
        assert me_res.status_code == 200
        assert me_res.json()["role"] == "admin"

        stats_res = client.get("/api/v1/admin/stats")
        assert stats_res.status_code == 200
        assert stats_res.json()["admin_users"] == 1
        assert stats_res.json()["total_users"] == 1


def test_dedicated_admin_login_succeeds_for_admin():
    _create_user(email="boss@quizclash.com", password="BossPassword123!", role="admin")

    with TestClient(app) as client:
        res = client.post(
            "/api/v1/auth/admin-login",
            json={"email": "boss@quizclash.com", "password": "BossPassword123!"},
        )
        assert res.status_code == 200
        assert res.json()["role"] == "admin"
        assert client.get("/api/v1/admin/me").status_code == 200


def test_dedicated_admin_login_rejects_regular_user_and_blocks_admin_routes():
    _create_user(email="student@quizclash.com", password="StudentPassword123!", role="user")

    with TestClient(app) as client:
        # Dedicated admin-login rejects regular users with 403 ADMIN_REQUIRED
        admin_login_res = client.post(
            "/api/v1/auth/admin-login",
            json={"email": "student@quizclash.com", "password": "StudentPassword123!"},
        )
        assert admin_login_res.status_code == 403
        assert admin_login_res.json()["detail"]["code"] == "ADMIN_REQUIRED"
        assert settings.ACCESS_COOKIE_NAME not in admin_login_res.cookies

        # Standard login succeeds for regular user, but /admin/* stays blocked
        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "student@quizclash.com", "password": "StudentPassword123!"},
        )
        assert login_res.status_code == 200
        assert login_res.json()["role"] == "user"
        assert client.get("/api/v1/admin/me").status_code == 403
        assert client.get("/api/v1/admin/stats").status_code == 403


def test_admin_login_rejects_wrong_password_and_inactive_admin():
    _create_user(
        email="disabled@quizclash.com",
        password="AdminPassword123!",
        role="admin",
        is_active=False,
    )
    _create_user(
        email="active@quizclash.com",
        password="AdminPassword123!",
        role="admin",
        is_active=True,
    )

    with TestClient(app) as client:
        disabled_res = client.post(
            "/api/v1/auth/admin-login",
            json={"email": "disabled@quizclash.com", "password": "AdminPassword123!"},
        )
        assert disabled_res.status_code == 403
        assert disabled_res.json()["detail"]["code"] == "ACCOUNT_DISABLED"

        bad_pw_res = client.post(
            "/api/v1/auth/admin-login",
            json={"email": "active@quizclash.com", "password": "WrongPassword999!"},
        )
        assert bad_pw_res.status_code == 401
        assert bad_pw_res.json()["detail"]["code"] == "INVALID_CREDENTIALS"
