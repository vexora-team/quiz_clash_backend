"""
Tests for admin profile editing (display name, email, preset/custom avatar, theme, language)
and admin password updates.
"""
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.rate_limit import rate_limiter
from app.core.security import hash_password
from app.db.models import User, UserSettings
from app.db.session import Base, get_db
from app.main import app


def _make_test_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)
    return client, TestingSessionLocal


def _seed_users(SessionLocal):
    rate_limiter.reset()
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    admin = User(
        email="admin@quizclash.com",
        password_hash=hash_password("AdminPass123"),
        display_name="Original Admin",
        role="admin",
        is_active=True,
        email_verified_at=now,
    )
    other = User(
        email="other@quizclash.com",
        password_hash=hash_password("OtherPass123"),
        display_name="Other User",
        role="user",
        is_active=True,
        email_verified_at=now,
    )
    db.add_all([admin, other])
    db.commit()
    db.close()


def test_admin_profile_update_name_email_avatar_preferences_and_password():
    client, SessionLocal = _make_test_client()
    try:
        _seed_users(SessionLocal)

        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "admin@quizclash.com", "password": "AdminPass123"},
        )
        assert login_res.status_code == 200, login_res.text

        # 1. Duplicate email should be rejected with 409
        dup_res = client.patch(
            "/api/v1/admin/profile",
            json={"email": "other@quizclash.com"},
        )
        assert dup_res.status_code == 409, dup_res.text
        assert dup_res.json()["detail"]["code"] == "EMAIL_ALREADY_EXISTS"

        # 2. Update display name, email, custom avatar data URL, theme & language
        tiny_png = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        upd_res = client.patch(
            "/api/v1/admin/profile",
            json={
                "display_name": "Super Admin",
                "email": "boss@quizclash.com",
                "avatar_url": tiny_png,
                "theme": "dark",
                "ui_language": "mm",
            },
        )
        assert upd_res.status_code == 200, upd_res.text
        body = upd_res.json()
        assert body["display_name"] == "Super Admin"
        assert body["email"] == "boss@quizclash.com"
        assert body["avatar_url"] == tiny_png

        # Verify theme & ui_language persisted in UserSettings
        settings_res = client.get("/api/v1/settings")
        assert settings_res.status_code == 200, settings_res.text
        s_body = settings_res.json()
        assert s_body["theme"] == "dark"
        assert s_body["ui_language"] == "mm"
        assert s_body["display_name"] == "Super Admin"

        # 3. Change admin password and re-login with new email & new password
        pw_res = client.post(
            "/api/v1/auth/change-password",
            json={
                "current_password": "AdminPass123",
                "new_password": "NewAdminPass456",
            },
        )
        assert pw_res.status_code == 200, pw_res.text

        client.post("/api/v1/auth/logout")
        relogin_res = client.post(
            "/api/v1/auth/login",
            json={"email": "boss@quizclash.com", "password": "NewAdminPass456"},
        )
        assert relogin_res.status_code == 200, relogin_res.text
        assert relogin_res.json()["display_name"] == "Super Admin"
    finally:
        app.dependency_overrides.clear()
