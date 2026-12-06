"""Authentication and user workspace management service."""

from __future__ import annotations

import hashlib
import hmac
import os
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import get_settings
from backend.models import User
from backend.schemas import UserCreate, UserLogin, UserProfileUpdate

DEFAULT_DEMO_EMAIL = "workspace@smartinvoice.ai"


def hash_password(password: str) -> str:
    """Hash a plaintext password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored salt:digest string."""
    try:
        salt_hex, digest_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False
    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return hmac.compare_digest(candidate, expected)


def register_user(db: Session, payload: UserCreate) -> User:
    """Create a new user account; raises ValueError if email already exists."""
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise ValueError("An account with this email already exists.")

    user = User(
        email=payload.email,
        full_name=payload.full_name,
        business_name=payload.business_name or f"{payload.full_name} Studio",
        default_currency=payload.default_currency.upper(),
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.flush()
    db.refresh(user)
    return user


def authenticate_user(db: Session, payload: UserLogin) -> Optional[User]:
    """Authenticate a user by email and password."""
    user = db.scalar(select(User).where(User.email == payload.email))
    if user is None or not user.is_active:
        return None
    if not verify_password(payload.password, user.password_hash):
        return None
    return user


def get_user_by_id(db: Session, user_id: int) -> Optional[User]:
    """Fetch an active user by ID."""
    return db.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))


def get_or_create_default_user(db: Session) -> User:
    """Return the default workspace user when AUTH_REQUIRED is disabled."""
    user = db.scalar(select(User).where(User.email == DEFAULT_DEMO_EMAIL))
    if user is not None:
        return user

    settings = get_settings()
    user = User(
        email=DEFAULT_DEMO_EMAIL,
        full_name="Alex Morgan",
        business_name="Morgan Consulting & Design",
        business_address="420 Market Street, Suite 500\nSan Francisco, CA 94105",
        business_email="billing@morganstudio.io",
        business_phone="+1 (415) 555-0192",
        tax_id="US-EIN-84-2910442",
        default_currency=settings.default_currency,
        password_hash=hash_password("SmartInvoiceDemo!2026"),
    )
    db.add(user)
    db.flush()
    db.refresh(user)
    return user


def update_user_profile(db: Session, user_id: int, payload: UserProfileUpdate) -> User:
    """Update user and business billing profile."""
    user = get_user_by_id(db, user_id)
    if user is None:
        raise ValueError("User not found.")

    user.full_name = payload.full_name.strip()
    user.business_name = payload.business_name.strip() if payload.business_name else None
    user.business_address = payload.business_address.strip() if payload.business_address else None
    user.business_email = payload.business_email
    user.business_phone = payload.business_phone.strip() if payload.business_phone else None
    user.tax_id = payload.tax_id.strip() if payload.tax_id else None
    user.default_currency = payload.default_currency.upper()
    db.flush()
    db.refresh(user)
    return user
