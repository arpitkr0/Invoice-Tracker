"""Formatting helpers for currency, dates, and status badges."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Union

CURRENCY_SYMBOLS = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "INR": "₹",
    "CAD": "C$",
    "AUD": "A$",
    "JPY": "¥",
}

STATUS_LABELS = {
    "paid": ("Paid", "badge-paid"),
    "unpaid": ("Unpaid", "badge-unpaid"),
    "partial": ("Partially Paid", "badge-partial"),
    "overdue": ("Overdue", "badge-overdue"),
    "draft": ("Draft", "badge-draft"),
    "cancelled": ("Cancelled", "badge-draft"),
}


def format_currency(amount: Union[Decimal, float, int, None], currency: str = "INR") -> str:
    """Format a monetary amount with currency symbol."""
    val = float(amount or 0)
    code = (currency or "INR").upper()
    symbol = CURRENCY_SYMBOLS.get(code, f"{code} ")
    return f"{symbol}{val:,.2f}"


def format_date(value: Union[date, str, None]) -> str:
    """Format a date into a clean human-readable string."""
    if value is None:
        return "-"
    if isinstance(value, str):
        return value
    return value.strftime("%b %d, %Y")


def status_badge_html(status: str) -> str:
    """Return HTML span for a styled status pill."""
    label, css_class = STATUS_LABELS.get(status.lower(), (status.title(), "badge-draft"))
    return f'<span class="status-badge {css_class}">{label}</span>'


def humanize_payment_method(method: str) -> str:
    """Format internal payment_method enum value for display."""
    mapping = {
        "cash": "Cash",
        "upi": "UPI",
        "bank_transfer": "Bank Transfer",
        "card": "Card",
        "credit_card": "Card",
        "paypal": "PayPal",
        "check": "Check",
        "other": "Other",
    }
    return mapping.get(method, method.replace("_", " ").title())
