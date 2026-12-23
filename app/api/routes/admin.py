"""
Admin management API routes (requires role == 'admin').
All endpoints read and mutate real database records.
"""
from datetime import datetime, timedelta, timezone
import json
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.deps import require_admin
from app.core.ids import parse_prefixed_id
from app.core.restrictions import get_active_restriction
from app.core.security import api_error
from app.db.models import (
    Attempt,
    CoinPackage,
    CreditTransaction,
    PaymentMethod,
    PaymentRequest,
    Quiz,
    User,
    UserSettings,
)
from app.db.session import get_db
from app.schemas.admin import (
    AdminAnalyticsResponse,
    AdminBanUserRequest,
    AdminCoinPackageCreate,
    AdminCoinPackageResponse,
    AdminCoinPackageUpdate,
    AdminDailyMetricPoint,
    AdminMonthlyMetricPoint,
    AdminPackageBreakdownItem,
    AdminPaymentMethodResponse,
    AdminPaymentMethodUpdate,
    AdminProfileUpdate,
    AdminQuizSummary,
    AdminStatsResponse,
    AdminSuspendUserRequest,
    AdminSystemConfigResponse,
    AdminUserUpdate,
)
from app.schemas.auth import MessageResponse, UserProfileResponse

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])

MAX_QR_IMAGE_CHARS = 3_000_000  # ~2MB base64 data URL


def _count_other_active_admins(db: Session, exclude_user_id: int) -> int:
    return (
        db.query(User)
        .filter(
            User.role == "admin",
            User.is_active.is_(True),
            User.id != exclude_user_id,
        )
        .count()
    )


def _serialize_coin_package(pkg: CoinPackage) -> AdminCoinPackageResponse:
    try:
        parsed_perks = json.loads(pkg.perks_json or "[]")
        perks = [str(item) for item in parsed_perks if str(item).strip()] if isinstance(parsed_perks, list) else []
    except Exception:
        perks = []

    tone = pkg.badge_tone if pkg.badge_tone in ("none", "primary", "dark") else "none"
    return AdminCoinPackageResponse(
        id=pkg.id,
        slug=pkg.slug,
        name=pkg.name,
        subtitle=pkg.subtitle or "",
        coins=int(pkg.coins),
        price_mmk=int(pkg.price_mmk),
        badge=pkg.badge or "",
        badge_tone=tone,
        featured=bool(pkg.featured),
        perks=perks,
        is_active=bool(pkg.is_active),
        sort_order=int(pkg.sort_order or 0),
        created_at=pkg.created_at,
        updated_at=pkg.updated_at,
    )


def _serialize_payment_method(m: PaymentMethod) -> AdminPaymentMethodResponse:
    return AdminPaymentMethodResponse(
        id=m.id,
        provider_key=m.provider_key,
        name=m.name,
        account_name=m.account_name,
        account_number=m.account_number,
        qr_image=m.qr_image,
        note=m.note or "",
        accent_color=m.accent_color or "#3B62D6",
        is_active=bool(m.is_active),
        sort_order=int(m.sort_order or 0),
        updated_at=m.updated_at,
    )


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _slugify(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    return cleaned or "coin_pack"


@router.get("/me", response_model=UserProfileResponse)
def get_admin_me(current_admin: User = Depends(require_admin)):
    """Return the authenticated administrator profile verified from the database."""
    return current_admin


@router.patch("/profile", response_model=UserProfileResponse)
def update_admin_profile(
    payload: AdminProfileUpdate,
    current_admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Update the authenticated admin's name, email, avatar, theme, and language."""
    if payload.display_name is not None:
        cleaned_name = payload.display_name.strip()
        if not cleaned_name:
            raise api_error(400, "VALIDATION_ERROR", "Display name cannot be empty.")
        current_admin.display_name = cleaned_name

    if payload.email is not None:
        normalized_email = str(payload.email).strip().lower()
        if normalized_email != current_admin.email.lower():
            existing = (
                db.query(User)
                .filter(User.email.ilike(normalized_email), User.id != current_admin.id)
                .first()
            )
            if existing is not None:
                raise api_error(
                    409,
                    "EMAIL_ALREADY_EXISTS",
                    "An account with this email already exists.",
                )
            current_admin.email = normalized_email

    if "avatar_url" in payload.model_fields_set:
        current_admin.avatar_url = payload.avatar_url

    if payload.theme is not None or payload.ui_language is not None:
        user_settings = (
            db.query(UserSettings)
            .filter(UserSettings.user_id == current_admin.id)
            .first()
        )
        if user_settings is None:
            user_settings = UserSettings(user_id=current_admin.id)
            db.add(user_settings)
            db.flush()
        if payload.theme is not None:
            user_settings.theme = payload.theme
        if payload.ui_language is not None:
            user_settings.ui_language = payload.ui_language
        user_settings.updated_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(current_admin)
    return current_admin


@router.get("/users", response_model=List[UserProfileResponse])
def list_users(
    q: Optional[str] = Query(default=None, description="Search by email or display name"),
    db: Session = Depends(get_db),
):
    """List all users, optionally filtered by search query."""
    query = db.query(User)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        query = query.filter(
            or_(
                User.email.ilike(pattern),
                User.display_name.ilike(pattern),
            )
        )
    users = query.order_by(User.id.asc()).all()
    for u in users:
        if u.account_status == "suspended" and u.suspended_until is not None:
            get_active_restriction(u, db)
    return users


@router.post("/users/{user_id}/suspend", response_model=UserProfileResponse)
def suspend_user(
    user_id: int,
    payload: AdminSuspendUserRequest,
    db: Session = Depends(get_db),
):
    """Temporarily suspend a user for N days with a required reason."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise api_error(404, "NOT_FOUND", "User not found.")

    if target.role == "admin" and target.is_active:
        if _count_other_active_admins(db, exclude_user_id=target.id) == 0:
            raise api_error(
                400,
                "FORBIDDEN",
                "Cannot suspend the last active admin.",
            )

    now = datetime.now(timezone.utc)
    target.account_status = "suspended"
    target.is_active = False
    target.restriction_reason = payload.reason.strip()
    target.restriction_days = payload.days
    target.suspended_until = now + timedelta(days=payload.days)
    target.restricted_at = now
    db.commit()
    db.refresh(target)
    return target


@router.post("/users/{user_id}/ban", response_model=UserProfileResponse)
def ban_user(
    user_id: int,
    payload: AdminBanUserRequest,
    db: Session = Depends(get_db),
):
    """Ban a user indefinitely with a required reason until an admin reviews and restores them."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise api_error(404, "NOT_FOUND", "User not found.")

    if target.role == "admin" and target.is_active:
        if _count_other_active_admins(db, exclude_user_id=target.id) == 0:
            raise api_error(
                400,
                "FORBIDDEN",
                "Cannot ban the last active admin.",
            )

    now = datetime.now(timezone.utc)
    target.account_status = "banned"
    target.is_active = False
    target.restriction_reason = payload.reason.strip()
    target.restriction_days = None
    target.suspended_until = None
    target.restricted_at = now
    db.commit()
    db.refresh(target)
    return target


@router.post("/users/{user_id}/restore", response_model=UserProfileResponse)
def restore_user(
    user_id: int,
    db: Session = Depends(get_db),
):
    """Unsuspend or unban a user after admin review and restore active access."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise api_error(404, "NOT_FOUND", "User not found.")

    target.account_status = "active"
    target.is_active = True
    target.restriction_reason = None
    target.restriction_days = None
    target.suspended_until = None
    target.restricted_at = None
    db.commit()
    db.refresh(target)
    return target


@router.patch("/users/{user_id}", response_model=UserProfileResponse)
def update_user(
    user_id: int,
    payload: AdminUserUpdate,
    db: Session = Depends(get_db),
):
    """Update a user's role and/or active status. Cannot demote/disable the last active admin."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise api_error(404, "NOT_FOUND", "User not found.")

    new_role = payload.role if payload.role is not None else target.role
    new_active = payload.is_active if payload.is_active is not None else target.is_active

    was_active_admin = target.role == "admin" and target.is_active
    will_be_active_admin = new_role == "admin" and new_active

    if was_active_admin and not will_be_active_admin:
        if _count_other_active_admins(db, exclude_user_id=target.id) == 0:
            raise api_error(
                400,
                "FORBIDDEN",
                "Cannot demote or deactivate the last active admin.",
            )

    target.role = new_role
    target.is_active = new_active
    if new_active:
        target.account_status = "active"
        target.restriction_reason = None
        target.restriction_days = None
        target.suspended_until = None
        target.restricted_at = None
    elif target.account_status == "active":
        target.account_status = "suspended"
    db.commit()
    db.refresh(target)
    return target


@router.delete("/users/{user_id}", response_model=MessageResponse)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
):
    """Delete a user. Cannot delete the last active admin."""
    target = db.query(User).filter(User.id == user_id).first()
    if not target:
        raise api_error(404, "NOT_FOUND", "User not found.")

    if target.role == "admin" and target.is_active:
        if _count_other_active_admins(db, exclude_user_id=target.id) == 0:
            raise api_error(
                400,
                "FORBIDDEN",
                "Cannot delete the last active admin.",
            )

    db.delete(target)
    db.commit()
    return {"message": "User deleted."}


@router.get("/quizzes", response_model=List[AdminQuizSummary])
def list_all_quizzes(db: Session = Depends(get_db)):
    """List all quizzes across all users."""
    quizzes = (
        db.query(Quiz)
        .options(selectinload(Quiz.owner), selectinload(Quiz.questions))
        .order_by(Quiz.id.desc())
        .all()
    )
    return [
        AdminQuizSummary(
            id=f"quiz_{q.id}",
            title=q.title,
            owner_id=q.owner_id,
            owner_email=q.owner.email if q.owner else None,
            source_type=q.source_type,
            status=q.status,
            question_count=len(q.questions),
            created_at=q.created_at,
        )
        for q in quizzes
    ]


@router.delete("/quizzes/{quiz_id}", response_model=MessageResponse)
def delete_any_quiz(quiz_id: str, db: Session = Depends(get_db)):
    """Delete any quiz by ID."""
    numeric_id = parse_prefixed_id(
        quiz_id, "quiz", status_code=404, detail="Quiz not found"
    )
    db_quiz = db.query(Quiz).filter(Quiz.id == numeric_id).first()
    if not db_quiz:
        raise api_error(404, "QUIZ_NOT_FOUND", "Quiz not found.")

    db.delete(db_quiz)
    db.commit()
    return {"message": "Quiz deleted."}


@router.get("/stats", response_model=AdminStatsResponse)
def get_admin_stats(db: Session = Depends(get_db)):
    """Return site-wide summary counts."""
    return AdminStatsResponse(
        total_users=db.query(User).count(),
        active_users=db.query(User).filter(User.is_active.is_(True)).count(),
        verified_users=db.query(User).filter(User.email_verified_at.isnot(None)).count(),
        admin_users=db.query(User).filter(User.role == "admin", User.is_active.is_(True)).count(),
        suspended_users=db.query(User).filter(User.account_status == "suspended").count(),
        banned_users=db.query(User).filter(User.account_status == "banned").count(),
        total_quizzes=db.query(Quiz).count(),
        total_attempts=db.query(Attempt).count(),
    )


@router.get("/analytics", response_model=AdminAnalyticsResponse)
def get_admin_analytics(db: Session = Depends(get_db)):
    """Return real database analytics aggregated from users, quizzes, payments, and coin transactions."""
    now = datetime.now(timezone.utc)
    users = db.query(User).all()
    quizzes = db.query(Quiz).all()
    payments = db.query(PaymentRequest).all()
    transactions = db.query(CreditTransaction).all()
    packages = (
        db.query(CoinPackage)
        .order_by(CoinPackage.sort_order.asc(), CoinPackage.id.asc())
        .all()
    )

    approved_payments = [p for p in payments if p.status == "approved"]
    pending_payments = [p for p in payments if p.status == "pending"]
    rejected_payments = [p for p in payments if p.status == "rejected"]

    approved_revenue_mmk = sum(int(p.amount_mmk or 0) for p in approved_payments)
    total_coins_credited = round(
        sum(float(tx.amount) for tx in transactions if float(tx.amount or 0) > 0), 1
    )
    total_coins_spent = round(
        sum(abs(float(tx.amount)) for tx in transactions if float(tx.amount or 0) < 0), 1
    )

    # Last 14 days real daily series
    daily_keys = []
    daily_map = {}
    for offset in range(13, -1, -1):
        day = (now - timedelta(days=offset)).date()
        label = day.strftime("%d %b")
        daily_keys.append((day, label))
        daily_map[day] = {"revenue_mmk": 0, "quizzes_created": 0, "users_joined": 0}

    for p in approved_payments:
        dt = _to_utc(p.created_at)
        if dt and dt.date() in daily_map:
            daily_map[dt.date()]["revenue_mmk"] += int(p.amount_mmk or 0)

    for q in quizzes:
        dt = _to_utc(q.created_at)
        if dt and dt.date() in daily_map:
            daily_map[dt.date()]["quizzes_created"] += 1

    for u in users:
        dt = _to_utc(u.created_at)
        if dt and dt.date() in daily_map:
            daily_map[dt.date()]["users_joined"] += 1

    daily_series = [
        AdminDailyMetricPoint(
            date=label,
            revenue_mmk=daily_map[day]["revenue_mmk"],
            quizzes_created=daily_map[day]["quizzes_created"],
            users_joined=daily_map[day]["users_joined"],
        )
        for day, label in daily_keys
    ]

    # Last 6 months real monthly series
    month_keys = []
    month_map = {}
    year, month = now.year, now.month
    for _ in range(6):
        month_keys.append((year, month))
        month_map[(year, month)] = {
            "revenue_mmk": 0,
            "coins_credited": 0.0,
            "coins_spent": 0.0,
            "quizzes_created": 0,
            "users_joined": 0,
        }
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    month_keys.reverse()

    for p in approved_payments:
        dt = _to_utc(p.created_at)
        if dt and (dt.year, dt.month) in month_map:
            month_map[(dt.year, dt.month)]["revenue_mmk"] += int(p.amount_mmk or 0)

    for tx in transactions:
        dt = _to_utc(tx.created_at)
        if dt and (dt.year, dt.month) in month_map:
            amt = float(tx.amount or 0)
            if amt > 0:
                month_map[(dt.year, dt.month)]["coins_credited"] += amt
            elif amt < 0:
                month_map[(dt.year, dt.month)]["coins_spent"] += abs(amt)

    for q in quizzes:
        dt = _to_utc(q.created_at)
        if dt and (dt.year, dt.month) in month_map:
            month_map[(dt.year, dt.month)]["quizzes_created"] += 1

    for u in users:
        dt = _to_utc(u.created_at)
        if dt and (dt.year, dt.month) in month_map:
            month_map[(dt.year, dt.month)]["users_joined"] += 1

    monthly_series = [
        AdminMonthlyMetricPoint(
            month=datetime(y, m, 1).strftime("%b"),
            revenue_mmk=month_map[(y, m)]["revenue_mmk"],
            coins_credited=round(month_map[(y, m)]["coins_credited"], 1),
            coins_spent=round(month_map[(y, m)]["coins_spent"], 1),
            quizzes_created=month_map[(y, m)]["quizzes_created"],
            users_joined=month_map[(y, m)]["users_joined"],
        )
        for y, m in month_keys
    ]

    # Package breakdown matched against real approved payments
    breakdown: List[AdminPackageBreakdownItem] = []
    for pkg in packages:
        matched = [
            p
            for p in approved_payments
            if int(p.amount_mmk or 0) == int(pkg.price_mmk)
            or round(float(p.coins or 0)) == int(pkg.coins)
        ]
        rev = sum(int(p.amount_mmk or 0) for p in matched)
        pct = round((rev / approved_revenue_mmk) * 100) if approved_revenue_mmk > 0 else 0
        breakdown.append(
            AdminPackageBreakdownItem(
                slug=pkg.slug,
                name=pkg.name,
                coins=int(pkg.coins),
                price_mmk=int(pkg.price_mmk),
                orders=len(matched),
                revenue_mmk=rev,
                percent=pct,
            )
        )

    return AdminAnalyticsResponse(
        approved_revenue_mmk=approved_revenue_mmk,
        approved_payments_count=len(approved_payments),
        pending_payments_count=len(pending_payments),
        rejected_payments_count=len(rejected_payments),
        total_coins_credited=total_coins_credited,
        total_coins_spent=total_coins_spent,
        active_packages_count=sum(1 for p in packages if p.is_active),
        total_packages_count=len(packages),
        daily_series=daily_series,
        monthly_series=monthly_series,
        package_breakdown=breakdown,
    )


@router.get("/coin-packages", response_model=List[AdminCoinPackageResponse])
def list_coin_packages(db: Session = Depends(get_db)):
    """List all coin packages stored in the database."""
    rows = (
        db.query(CoinPackage)
        .order_by(CoinPackage.sort_order.asc(), CoinPackage.id.asc())
        .all()
    )
    return [_serialize_coin_package(r) for r in rows]


@router.post(
    "/coin-packages",
    response_model=AdminCoinPackageResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_coin_package(
    payload: AdminCoinPackageCreate,
    db: Session = Depends(get_db),
):
    """Create a new coin package in the database."""
    base_slug = _slugify(payload.name)
    slug = base_slug
    suffix = 1
    while db.query(CoinPackage).filter(CoinPackage.slug == slug).first() is not None:
        suffix += 1
        slug = f"{base_slug}_{suffix}"

    max_order = db.query(CoinPackage).count()
    pkg = CoinPackage(
        slug=slug,
        name=payload.name.strip(),
        subtitle=payload.subtitle.strip(),
        coins=payload.coins,
        price_mmk=payload.price_mmk,
        badge=payload.badge.strip(),
        badge_tone=payload.badge_tone,
        featured=payload.featured,
        perks_json=json.dumps([p.strip() for p in payload.perks if p.strip()]),
        is_active=payload.is_active,
        sort_order=max_order + 1,
    )
    db.add(pkg)
    db.commit()
    db.refresh(pkg)
    return _serialize_coin_package(pkg)


@router.patch("/coin-packages/{package_id}", response_model=AdminCoinPackageResponse)
def update_coin_package(
    package_id: int,
    payload: AdminCoinPackageUpdate,
    db: Session = Depends(get_db),
):
    """Update an existing coin package in the database."""
    pkg = db.query(CoinPackage).filter(CoinPackage.id == package_id).first()
    if not pkg:
        raise api_error(404, "NOT_FOUND", "Coin package not found.")

    if payload.name is not None:
        pkg.name = payload.name.strip()
    if payload.subtitle is not None:
        pkg.subtitle = payload.subtitle.strip()
    if payload.coins is not None:
        pkg.coins = payload.coins
    if payload.price_mmk is not None:
        pkg.price_mmk = payload.price_mmk
    if payload.badge is not None:
        pkg.badge = payload.badge.strip()
    if payload.badge_tone is not None:
        pkg.badge_tone = payload.badge_tone
    if payload.featured is not None:
        pkg.featured = payload.featured
    if payload.perks is not None:
        pkg.perks_json = json.dumps([p.strip() for p in payload.perks if p.strip()])
    if payload.is_active is not None:
        pkg.is_active = payload.is_active
    if payload.sort_order is not None:
        pkg.sort_order = payload.sort_order

    pkg.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(pkg)
    return _serialize_coin_package(pkg)


@router.delete("/coin-packages/{package_id}", response_model=MessageResponse)
def delete_coin_package(
    package_id: int,
    db: Session = Depends(get_db),
):
    """Delete a coin package from the database."""
    pkg = db.query(CoinPackage).filter(CoinPackage.id == package_id).first()
    if not pkg:
        raise api_error(404, "NOT_FOUND", "Coin package not found.")
    db.delete(pkg)
    db.commit()
    return {"message": "Coin package deleted."}


@router.get("/payment-methods", response_model=List[AdminPaymentMethodResponse])
def list_payment_methods(db: Session = Depends(get_db)):
    """List all receiving QR payment methods stored in the database."""
    rows = (
        db.query(PaymentMethod)
        .order_by(PaymentMethod.sort_order.asc(), PaymentMethod.id.asc())
        .all()
    )
    return [_serialize_payment_method(r) for r in rows]


@router.patch("/payment-methods/{method_id}", response_model=AdminPaymentMethodResponse)
def update_payment_method(
    method_id: int,
    payload: AdminPaymentMethodUpdate,
    db: Session = Depends(get_db),
):
    """Update a receiving QR payment method (account info, QR photo, active status)."""
    method = db.query(PaymentMethod).filter(PaymentMethod.id == method_id).first()
    if not method:
        raise api_error(404, "NOT_FOUND", "Payment method not found.")

    if payload.name is not None:
        method.name = payload.name.strip()
    if payload.account_name is not None:
        method.account_name = payload.account_name.strip()
    if payload.account_number is not None:
        method.account_number = payload.account_number.strip()
    if "qr_image" in payload.model_fields_set:
        if payload.qr_image is not None:
            cleaned = payload.qr_image.strip()
            if cleaned and len(cleaned) > MAX_QR_IMAGE_CHARS:
                raise api_error(422, "VALIDATION_ERROR", "QR image is too large (max ~2MB).")
            if cleaned and not cleaned.startswith("data:image/"):
                raise api_error(422, "VALIDATION_ERROR", "QR image must be a valid image data URL.")
            method.qr_image = cleaned or None
        else:
            method.qr_image = None
    if payload.note is not None:
        method.note = payload.note.strip()
    if payload.accent_color is not None:
        method.accent_color = payload.accent_color.strip()
    if payload.is_active is not None:
        method.is_active = payload.is_active

    method.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(method)
    return _serialize_payment_method(method)


@router.get("/system-config", response_model=AdminSystemConfigResponse)
def get_admin_system_config():
    """Return non-secret live backend runtime settings."""
    if settings.BREVO_API_KEY:
        email_provider = "brevo"
    elif settings.SMTP_HOST:
        email_provider = "smtp"
    else:
        email_provider = "console"

    return AdminSystemConfigResponse(
        environment=settings.ENVIRONMENT,
        app_base_url=settings.APP_BASE_URL,
        max_upload_size_mb=settings.MAX_UPLOAD_SIZE_MB,
        allowed_file_types=list(settings.ALLOWED_FILE_TYPES),
        default_questions_per_quiz=settings.DEFAULT_QUESTIONS_PER_QUIZ,
        min_definitions_for_generation=settings.MIN_DEFINITIONS_FOR_GENERATION,
        pdf_font_name=settings.PDF_FONT_NAME,
        llm_configured=bool(settings.LLM_API_KEY),
        llm_model=settings.LLM_MODEL,
        llm_max_tokens=settings.LLM_MAX_TOKENS,
        llm_max_input_chars=settings.LLM_MAX_INPUT_CHARS,
        llm_timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        llm_max_keywords=settings.LLM_MAX_KEYWORDS,
        rate_limit_llm_max_requests=settings.RATE_LIMIT_LLM_MAX_REQUESTS,
        rate_limit_llm_window_seconds=settings.RATE_LIMIT_LLM_WINDOW_SECONDS,
        access_token_expire_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        refresh_token_expire_days=settings.REFRESH_TOKEN_EXPIRE_DAYS,
        email_token_expire_hours=settings.EMAIL_TOKEN_EXPIRE_HOURS,
        password_reset_expire_hours=settings.PASSWORD_RESET_EXPIRE_HOURS,
        cookie_secure=bool(settings.COOKIE_SECURE),
        cookie_samesite=settings.COOKIE_SAMESITE,
        rate_limit_auth_max_requests=settings.RATE_LIMIT_AUTH_MAX_REQUESTS,
        rate_limit_auth_window_seconds=settings.RATE_LIMIT_AUTH_WINDOW_SECONDS,
        email_provider=email_provider,
        email_from_name=settings.BREVO_FROM_NAME,
        email_from_address=settings.SMTP_FROM_EMAIL,
        smtp_host=settings.SMTP_HOST,
        smtp_port=settings.SMTP_PORT,
        smtp_use_tls=bool(settings.SMTP_USE_TLS),
    )
