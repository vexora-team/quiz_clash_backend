"""
Pydantic schemas for admin management, analytics, coin packages, payment methods, and system config.
"""
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


class AdminUserUpdate(BaseModel):
    role: Optional[Literal["user", "admin"]] = None
    is_active: Optional[bool] = None


class AdminSuspendUserRequest(BaseModel):
    days: int = Field(..., ge=1, le=365)
    reason: str = Field(..., min_length=2, max_length=500)


class AdminBanUserRequest(BaseModel):
    reason: str = Field(..., min_length=2, max_length=500)


class AdminQuizSummary(BaseModel):
    id: str
    title: str
    owner_id: Optional[int] = None
    owner_email: Optional[str] = None
    source_type: str
    status: str
    question_count: int
    created_at: datetime


class AdminStatsResponse(BaseModel):
    total_users: int
    active_users: int
    verified_users: int
    admin_users: int
    suspended_users: int = 0
    banned_users: int = 0
    total_quizzes: int
    total_attempts: int


class AdminDailyMetricPoint(BaseModel):
    date: str
    revenue_mmk: int
    quizzes_created: int
    users_joined: int


class AdminMonthlyMetricPoint(BaseModel):
    month: str
    revenue_mmk: int
    coins_credited: float
    coins_spent: float
    quizzes_created: int
    users_joined: int


class AdminPackageBreakdownItem(BaseModel):
    slug: str
    name: str
    coins: int
    price_mmk: int
    orders: int
    revenue_mmk: int
    percent: int


class AdminAnalyticsResponse(BaseModel):
    approved_revenue_mmk: int
    approved_payments_count: int
    pending_payments_count: int
    rejected_payments_count: int
    total_coins_credited: float
    total_coins_spent: float
    active_packages_count: int
    total_packages_count: int
    daily_series: List[AdminDailyMetricPoint]
    monthly_series: List[AdminMonthlyMetricPoint]
    package_breakdown: List[AdminPackageBreakdownItem]


class AdminCoinPackageCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    subtitle: str = Field(default="", max_length=255)
    coins: int = Field(..., ge=1, le=100000)
    price_mmk: int = Field(..., ge=100, le=100000000)
    badge: str = Field(default="", max_length=40)
    badge_tone: Literal["none", "primary", "dark"] = "none"
    featured: bool = False
    perks: List[str] = Field(default_factory=list)
    is_active: bool = True


class AdminCoinPackageUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    subtitle: Optional[str] = Field(default=None, max_length=255)
    coins: Optional[int] = Field(default=None, ge=1, le=100000)
    price_mmk: Optional[int] = Field(default=None, ge=100, le=100000000)
    badge: Optional[str] = Field(default=None, max_length=40)
    badge_tone: Optional[Literal["none", "primary", "dark"]] = None
    featured: Optional[bool] = None
    perks: Optional[List[str]] = None
    is_active: Optional[bool] = None
    sort_order: Optional[int] = None


class AdminCoinPackageResponse(BaseModel):
    id: int
    slug: str
    name: str
    subtitle: str
    coins: int
    price_mmk: int
    badge: str
    badge_tone: Literal["none", "primary", "dark"]
    featured: bool
    perks: List[str]
    is_active: bool
    sort_order: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AdminPaymentMethodUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    account_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    account_number: Optional[str] = Field(default=None, min_length=1, max_length=60)
    qr_image: Optional[str] = None
    note: Optional[str] = Field(default=None, max_length=255)
    accent_color: Optional[str] = Field(default=None, max_length=20)
    is_active: Optional[bool] = None


class AdminPaymentMethodResponse(BaseModel):
    id: int
    provider_key: str
    name: str
    account_name: str
    account_number: str
    qr_image: Optional[str] = None
    note: str
    accent_color: str
    is_active: bool
    sort_order: int
    updated_at: Optional[datetime] = None


class AdminSystemConfigResponse(BaseModel):
    environment: str
    app_base_url: str
    max_upload_size_mb: int
    allowed_file_types: List[str]
    default_questions_per_quiz: int
    min_definitions_for_generation: int
    pdf_font_name: str
    llm_configured: bool
    llm_model: str
    llm_max_tokens: int
    llm_max_input_chars: int
    llm_timeout_seconds: int
    llm_max_keywords: int
    rate_limit_llm_max_requests: int
    rate_limit_llm_window_seconds: int
    access_token_expire_minutes: int
    refresh_token_expire_days: int
    email_token_expire_hours: int
    password_reset_expire_hours: int
    cookie_secure: bool
    cookie_samesite: str
    rate_limit_auth_max_requests: int
    rate_limit_auth_window_seconds: int
    email_provider: str
    email_from_name: str
    email_from_address: str
    smtp_host: Optional[str] = None
    smtp_port: int
    smtp_use_tls: bool
