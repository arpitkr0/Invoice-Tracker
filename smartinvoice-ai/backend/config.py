"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"

# Load .env file if present; does not override existing environment variables
load_dotenv(dotenv_path=ENV_PATH, override=False)


def _resolve_database_url(raw_url: str) -> str:
    """Resolve relative SQLite paths relative to the project root."""
    if raw_url.startswith("sqlite:///") and not raw_url.startswith("sqlite:////"):
        rel_path = raw_url.removeprefix("sqlite:///")
        if rel_path == ":memory:":
            return raw_url
        abs_path = (BASE_DIR / rel_path).resolve()
        abs_path.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{abs_path.as_posix()}"
    return raw_url


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    """Immutable application settings."""

    app_name: str
    gemini_api_key: str
    gemini_model: str
    database_url: str
    default_currency: str
    default_tax_rate: float
    auth_required: bool

    @property
    def is_ai_configured(self) -> bool:
        key = self.gemini_api_key.strip()
        return bool(key) and key != "your_gemini_api_key_here"


def get_settings() -> Settings:
    """Read current settings from environment."""
    load_dotenv(dotenv_path=ENV_PATH, override=False)
    raw_db_url = os.getenv("DATABASE_URL", "sqlite:///./data/smartinvoice.db")
    try:
        tax_rate = float(os.getenv("DEFAULT_TAX_RATE", "0.0"))
    except ValueError:
        tax_rate = 0.0

    return Settings(
        app_name=os.getenv("APP_NAME", "SmartInvoice AI"),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash"),
        database_url=_resolve_database_url(raw_db_url),
        default_currency=os.getenv("DEFAULT_CURRENCY", "INR").upper(),
        default_tax_rate=tax_rate,
        auth_required=_parse_bool(os.getenv("AUTH_REQUIRED"), default=False),
    )
