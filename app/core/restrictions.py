"""
Helpers for timed account suspension (auto-expiring) and indefinite bans (admin review required).
"""
from datetime import datetime, timezone
import math
from typing import Any, Dict, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.db.models import User


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_active_restriction(user: User, db: Session) -> Optional[Dict[str, Any]]:
    """
    Check if a user is currently suspended or banned.
    Automatically lifts expired timed suspensions and persists the restoration.
    """
    status = (user.account_status or "active").strip().lower()
    now = datetime.now(timezone.utc)

    if status == "suspended":
        until_utc = _as_utc(user.suspended_until)
        if until_utc is not None and now >= until_utc:
            user.account_status = "active"
            user.is_active = True
            user.restriction_reason = None
            user.restriction_days = None
            user.suspended_until = None
            user.restricted_at = None
            db.commit()
            db.refresh(user)
            return None

        remaining_days = None
        if until_utc is not None:
            remaining_seconds = max(0.0, (until_utc - now).total_seconds())
            remaining_days = max(1, math.ceil(remaining_seconds / 86400.0))

        return {
            "status": "suspended",
            "reason": user.restriction_reason or "Account temporarily suspended by an administrator.",
            "days": user.restriction_days,
            "remaining_days": remaining_days,
            "suspended_until": until_utc.isoformat() if until_utc else None,
        }

    if status == "banned":
        return {
            "status": "banned",
            "reason": user.restriction_reason or "Account banned by an administrator.",
            "days": None,
            "remaining_days": None,
            "suspended_until": None,
        }

    if not user.is_active:
        return {
            "status": "disabled",
            "reason": user.restriction_reason or "This account has been deactivated by an administrator.",
            "days": user.restriction_days,
            "remaining_days": None,
            "suspended_until": None,
        }

    return None


def raise_if_user_restricted(user: User, db: Session) -> None:
    """Raise a structured 403 HTTPException containing restriction details if suspended/banned."""
    restriction = get_active_restriction(user, db)
    if restriction is None:
        return

    if restriction["status"] == "banned":
        code = "ACCOUNT_BANNED"
        message = (
            f"Your account has been banned. Reason: {restriction['reason']} "
            "Access will remain restricted until an administrator reviews and restores your account."
        )
    elif restriction["status"] == "disabled":
        code = "ACCOUNT_DISABLED"
        message = restriction["reason"]
    else:
        code = "ACCOUNT_SUSPENDED"
        days_part = (
            f" for {restriction['remaining_days']} day(s)"
            if restriction.get("remaining_days")
            else ""
        )
        message = (
            f"Your account has been suspended{days_part}. "
            f"Reason: {restriction['reason']}"
        )

    raise HTTPException(
        status_code=403,
        detail={
            "code": code,
            "message": message,
            "restriction": restriction,
        },
    )
