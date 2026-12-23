"""
Full-stack database & API tests for Admin Coin Packages, QR Payment Methods,
and Customer Payment Slip submission + Admin Approval flow.
"""
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.rate_limit import rate_limiter
from app.core.security import hash_password
from app.db.models import CoinPackage, PaymentMethod, User
from app.db.session import Base, get_db
from app.main import app


def _make_test_client():
    rate_limiter.reset()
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
    return TestClient(app), TestingSessionLocal


def _seed_db(SessionLocal):
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    admin = User(
        email="admin@quizclash.com",
        password_hash=hash_password("AdminPass123"),
        display_name="Admin",
        role="admin",
        is_active=True,
        email_verified_at=now,
    )
    customer = User(
        email="buyer@quizclash.com",
        password_hash=hash_password("BuyerPass123"),
        display_name="Buyer",
        role="user",
        is_active=True,
        coins=100.0,
        email_verified_at=now,
    )
    wave = PaymentMethod(
        provider_key="wavepay",
        name="WavePay",
        account_name="QuizClash Official",
        account_number="09-7900-33445",
        note="Upload WavePay screenshot",
        accent_color="#F59E0B",
        is_active=True,
        sort_order=1,
    )
    kbz = PaymentMethod(
        provider_key="kbzpay",
        name="KBZPay",
        account_name="QuizClash Official",
        account_number="09-7700-11223",
        note="Scan QR in KBZPay",
        accent_color="#3B62D6",
        is_active=True,
        sort_order=2,
    )
    db.add_all([admin, customer, wave, kbz])
    db.commit()
    db.close()


def test_admin_packages_qr_methods_and_customer_credits_sync():
    admin_client, SessionLocal = _make_test_client()
    customer_client = TestClient(app)
    try:
        _seed_db(SessionLocal)

        assert (
            admin_client.post(
                "/api/v1/auth/login",
                json={"email": "admin@quizclash.com", "password": "AdminPass123"},
            ).status_code
            == 200
        )
        assert (
            customer_client.post(
                "/api/v1/auth/login",
                json={"email": "buyer@quizclash.com", "password": "BuyerPass123"},
            ).status_code
            == 200
        )

        # 1. Admin creates a new Coin Package in DB
        create_pkg = admin_client.post(
            "/api/v1/admin/coin-packages",
            json={
                "name": "Mega Study Pack",
                "subtitle": "For heavy exam prep",
                "coins": 350,
                "price_mmk": 20000,
                "badge": "BEST VALUE",
                "badge_tone": "dark",
                "featured": True,
                "perks": ["350 coins", "Instant credit"],
                "is_active": True,
            },
        )
        assert create_pkg.status_code == 201, create_pkg.text
        pkg = create_pkg.json()
        pkg_id = pkg["id"]

        # 2. Admin edits the package price & coins
        edit_pkg = admin_client.patch(
            f"/api/v1/admin/coin-packages/{pkg_id}",
            json={"coins": 400, "price_mmk": 22000},
        )
        assert edit_pkg.status_code == 200, edit_pkg.text
        assert edit_pkg.json()["coins"] == 400

        # 3. Admin updates WavePay QR image + account number, and disables KBZPay
        methods = admin_client.get("/api/v1/admin/payment-methods").json()
        wave_id = next(m["id"] for m in methods if m["provider_key"] == "wavepay")
        kbz_id = next(m["id"] for m in methods if m["provider_key"] == "kbzpay")

        tiny_qr = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
        upd_wave = admin_client.patch(
            f"/api/v1/admin/payment-methods/{wave_id}",
            json={
                "account_name": "QuizClash Treasury",
                "account_number": "09-1234-56789",
                "qr_image": tiny_qr,
                "note": "Include your email",
            },
        )
        assert upd_wave.status_code == 200, upd_wave.text
        assert upd_wave.json()["qr_image"] == tiny_qr

        dis_kbz = admin_client.patch(
            f"/api/v1/admin/payment-methods/{kbz_id}",
            json={"is_active": False},
        )
        assert dis_kbz.status_code == 200

        # 4. Customer GET /api/v1/credits sees REAL DB package & active WavePay QR (and NOT disabled KBZPay)
        overview = customer_client.get("/api/v1/credits")
        assert overview.status_code == 200, overview.text
        ov = overview.json()
        assert len(ov["packs"]) == 1
        assert ov["packs"][0]["name"] == "Mega Study Pack"
        assert ov["packs"][0]["coins"] == 400.0
        assert ov["packs"][0]["amount_mmk"] == 22000
        assert len(ov["payment_methods"]) == 1
        assert ov["payment_methods"][0]["id"] == "wavepay"
        assert ov["payment_methods"][0]["account_number"] == "09-1234-56789"
        assert ov["payment_methods"][0]["qr_image"] == tiny_qr

        # 5. Customer submits WavePay slip (and disabled KBZPay is rejected)
        bad_slip = customer_client.post(
            "/api/v1/credits/payment-requests",
            json={
                "provider": "kbzpay",
                "coins": 400,
                "amount_mmk": 22000,
                "sender_name": "Buyer",
                "sender_phone": "09111222333",
                "transaction_id": "TX-BLOCKED-1",
            },
        )
        assert bad_slip.status_code == 400

        good_slip = customer_client.post(
            "/api/v1/credits/payment-requests",
            json={
                "provider": "wavepay",
                "coins": 400,
                "amount_mmk": 22000,
                "sender_name": "Buyer",
                "sender_phone": "09111222333",
                "transaction_id": "WAVE-TX-998877",
                "receipt_image": tiny_qr,
            },
        )
        assert good_slip.status_code == 201, good_slip.text
        slip_id = good_slip.json()["id"]

        # 6. Admin approves the WavePay slip -> customer balance jumps 100 -> 500
        approve = admin_client.post(
            f"/api/v1/admin/payment-requests/{slip_id}/approve",
            json={"admin_note": "Verified on WavePay"},
        )
        assert approve.status_code == 200, approve.text
        assert approve.json()["status"] == "approved"

        me = customer_client.get("/api/v1/auth/me").json()
        assert me["coins"] == 500.0

        # 7. Admin hides & deletes package -> customer credits reflects empty list
        hide_pkg = admin_client.patch(
            f"/api/v1/admin/coin-packages/{pkg_id}",
            json={"is_active": False},
        )
        assert hide_pkg.status_code == 200
        assert customer_client.get("/api/v1/credits").json()["packs"] == []

        del_pkg = admin_client.delete(f"/api/v1/admin/coin-packages/{pkg_id}")
        assert del_pkg.status_code == 200
        assert admin_client.get("/api/v1/admin/coin-packages").json() == []
    finally:
        app.dependency_overrides.clear()
