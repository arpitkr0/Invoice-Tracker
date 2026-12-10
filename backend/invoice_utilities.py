"""
SmartInvoice AI - Standalone Invoice Utility Toolkit
===================================================

A dependency-light collection of reusable helpers for invoice workflows.

This module is intentionally standalone. It does not modify or import the
existing SmartInvoice AI application, database models, Streamlit pages, or
service layer. You can add it to the repository and integrate individual
helpers later when needed.

Included areas
--------------
* Decimal-safe money and tax calculations
* Invoice line-item and invoice-total calculations
* Invoice number generation and validation
* Client and invoice input validation
* Payment recording, allocation, and balance calculations
* Due-date and overdue utilities
* Currency and date formatting
* Invoice aging and financial summaries
* CSV import/export helpers
* JSON serialization helpers
* Lightweight filtering, sorting, and pagination
* Custom exceptions and typed data structures

Only Python's standard library is required.
"""

from __future__ import annotations

import csv
import io
import json
import re
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from enum import Enum
from pathlib import Path
from typing import (
    Any,
    Iterable,
    Iterator,
    Mapping,
    MutableMapping,
    Optional,
    Sequence,
)


# ---------------------------------------------------------------------------
# Constants and defaults
# ---------------------------------------------------------------------------

ZERO = Decimal("0.00")
ONE_HUNDRED = Decimal("100")
DEFAULT_CURRENCY = "INR"
DEFAULT_TAX_RATE = Decimal("18.0")
DEFAULT_DATE_FORMAT = "%d-%m-%Y"
INVOICE_NUMBER_PATTERN = re.compile(r"^INV-(\d{4})-(\d{4,})$")
CURRENCY_SYMBOLS = {
    "INR": "₹",
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "CAD": "C$",
    "AUD": "A$",
    "SGD": "S$",
    "AED": "د.إ",
}


# ---------------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------------

class InvoiceUtilityError(Exception):
    """Base exception for errors raised by this utility module."""


class ValidationError(InvoiceUtilityError):
    """Raised when invoice or client data fails validation."""


class CalculationError(InvoiceUtilityError):
    """Raised when a financial calculation cannot be completed safely."""


class PaymentError(InvoiceUtilityError):
    """Raised when a payment operation violates a business rule."""


class ImportExportError(InvoiceUtilityError):
    """Raised when invoice data cannot be imported or exported."""


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class InvoiceStatus(str, Enum):
    DRAFT = "draft"
    UNPAID = "unpaid"
    PARTIAL = "partial"
    PAID = "paid"
    OVERDUE = "overdue"
    CANCELLED = "cancelled"


class PaymentMethod(str, Enum):
    CASH = "cash"
    UPI = "upi"
    BANK_TRANSFER = "bank_transfer"
    CARD = "card"
    OTHER = "other"


class AgingBucket(str, Enum):
    CURRENT = "current"
    DAYS_1_TO_30 = "1-30 days"
    DAYS_31_TO_60 = "31-60 days"
    DAYS_61_TO_90 = "61-90 days"
    OVER_90_DAYS = "over 90 days"


# ---------------------------------------------------------------------------
# Decimal and money helpers
# ---------------------------------------------------------------------------

def to_decimal(value: Any, *, field_name: str = "amount") -> Decimal:
    """Convert a supported value to Decimal without binary-float arithmetic."""
    if isinstance(value, Decimal):
        result = value
    else:
        try:
            result = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ValidationError(f"{field_name} must be a valid number.") from exc

    if not result.is_finite():
        raise ValidationError(f"{field_name} must be finite.")
    return result


def quantize_money(value: Any) -> Decimal:
    """Round a monetary value to two decimal places using half-up rounding."""
    amount = to_decimal(value)
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def ensure_non_negative(value: Any, *, field_name: str = "amount") -> Decimal:
    """Return a Decimal value after checking that it is not negative."""
    amount = to_decimal(value, field_name=field_name)
    if amount < 0:
        raise ValidationError(f"{field_name} cannot be negative.")
    return amount


def ensure_positive(value: Any, *, field_name: str = "amount") -> Decimal:
    """Return a Decimal value after checking that it is greater than zero."""
    amount = to_decimal(value, field_name=field_name)
    if amount <= 0:
        raise ValidationError(f"{field_name} must be greater than zero.")
    return amount


def calculate_percentage(base: Any, rate: Any) -> Decimal:
    """Calculate a percentage amount and round the result to cents."""
    base_value = to_decimal(base, field_name="base")
    rate_value = ensure_non_negative(rate, field_name="rate")
    return quantize_money(base_value * rate_value / ONE_HUNDRED)


def apply_percentage_discount(amount: Any, rate: Any) -> Decimal:
    """Return the discount amount for a percentage discount."""
    gross = ensure_non_negative(amount)
    discount_rate = ensure_non_negative(rate, field_name="discount rate")
    if discount_rate > ONE_HUNDRED:
        raise ValidationError("Discount rate cannot exceed 100%.")
    return calculate_percentage(gross, discount_rate)


def apply_fixed_discount(amount: Any, discount: Any) -> Decimal:
    """Apply a fixed discount, never allowing the result to become negative."""
    gross = ensure_non_negative(amount)
    reduction = ensure_non_negative(discount, field_name="discount")
    if reduction > gross:
        raise ValidationError("Discount cannot exceed the amount.")
    return quantize_money(gross - reduction)


def split_tax(total_inclusive: Any, rate: Any) -> tuple[Decimal, Decimal]:
    """Split a tax-inclusive total into taxable base and tax amount."""
    total = ensure_non_negative(total_inclusive, field_name="total")
    tax_rate = ensure_non_negative(rate, field_name="tax rate")
    if tax_rate == 0:
        return quantize_money(total), ZERO
    divisor = Decimal("1") + tax_rate / ONE_HUNDRED
    base = quantize_money(total / divisor)
    tax = quantize_money(total - base)
    return base, tax


def add_tax(taxable_amount: Any, rate: Any) -> tuple[Decimal, Decimal]:
    """Return (tax amount, tax-inclusive total)."""
    base = ensure_non_negative(taxable_amount, field_name="taxable amount")
    tax_rate = ensure_non_negative(rate, field_name="tax rate")
    tax = calculate_percentage(base, tax_rate)
    return tax, quantize_money(base + tax)


def format_decimal(value: Any, places: int = 2) -> str:
    """Format a Decimal with a fixed number of decimal places."""
    if places < 0 or places > 8:
        raise ValidationError("Decimal places must be between 0 and 8.")
    number = to_decimal(value)
    quantum = Decimal("1").scaleb(-places)
    return f"{number.quantize(quantum, rounding=ROUND_HALF_UP):,.{places}f}"


def format_currency(
    amount: Any,
    currency: str = DEFAULT_CURRENCY,
    *,
    include_code: bool = False,
) -> str:
    """Format a monetary value with a known symbol or currency code."""
    code = normalize_currency(currency)
    symbol = CURRENCY_SYMBOLS.get(code, f"{code} ")
    rendered = f"{symbol}{format_decimal(amount)}"
    return f"{rendered} {code}" if include_code else rendered


def normalize_currency(currency: str | None) -> str:
    """Normalize a currency code to uppercase and validate its shape."""
    code = (currency or DEFAULT_CURRENCY).strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValidationError("Currency must be a three-letter ISO-style code.")
    return code


def convert_currency_amount(
    amount: Any,
    exchange_rate: Any,
) -> Decimal:
    """Convert an amount using a supplied rate; no live FX lookup is performed."""
    value = to_decimal(amount)
    rate = ensure_positive(exchange_rate, field_name="exchange rate")
    return quantize_money(value * rate)


# ---------------------------------------------------------------------------
# Line-item models and calculations
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class InvoiceLine:
    """One invoice line with a description, quantity, and unit price."""

    description: str
    quantity: Decimal
    unit_price: Decimal

    def __post_init__(self) -> None:
        object.__setattr__(self, "description", self.description.strip())
        object.__setattr__(self, "quantity", to_decimal(self.quantity, field_name="quantity"))
        object.__setattr__(self, "unit_price", to_decimal(self.unit_price, field_name="unit price"))
        if not self.description:
            raise ValidationError("Line-item description is required.")
        if self.quantity <= 0:
            raise ValidationError("Line-item quantity must be greater than zero.")
        if self.unit_price < 0:
            raise ValidationError("Line-item unit price cannot be negative.")

    @property
    def line_total(self) -> Decimal:
        return quantize_money(self.quantity * self.unit_price)

    def to_dict(self) -> dict[str, str]:
        return {
            "description": self.description,
            "quantity": str(self.quantity),
            "unit_price": str(self.unit_price),
            "line_total": str(self.line_total),
        }


@dataclass(frozen=True)
class InvoiceTotals:
    """Calculated invoice totals."""

    subtotal: Decimal
    discount: Decimal
    taxable_amount: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    total: Decimal

    @property
    def discount_percentage(self) -> Decimal:
        if self.subtotal == 0:
            return ZERO
        return (self.discount / self.subtotal * ONE_HUNDRED).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )


def calculate_subtotal(items: Iterable[InvoiceLine]) -> Decimal:
    """Calculate the sum of all line totals."""
    return quantize_money(sum((item.line_total for item in items), ZERO))


def calculate_invoice_totals(
    items: Sequence[InvoiceLine],
    *,
    discount: Any = ZERO,
    tax_rate: Any = DEFAULT_TAX_RATE,
) -> InvoiceTotals:
    """Calculate subtotal, discount, tax, and final invoice total."""
    if not items:
        raise CalculationError("An invoice must contain at least one line item.")

    subtotal = calculate_subtotal(items)
    discount_value = ensure_non_negative(discount, field_name="discount")
    tax_value = ensure_non_negative(tax_rate, field_name="tax rate")

    if discount_value > subtotal:
        raise CalculationError("Discount cannot exceed the invoice subtotal.")
    if tax_value > ONE_HUNDRED:
        raise CalculationError("Tax rate cannot exceed 100%.")

    taxable = quantize_money(subtotal - discount_value)
    tax_amount = calculate_percentage(taxable, tax_value)
    total = quantize_money(taxable + tax_amount)

    return InvoiceTotals(
        subtotal=subtotal,
        discount=quantize_money(discount_value),
        taxable_amount=taxable,
        tax_rate=tax_value,
        tax_amount=tax_amount,
        total=total,
    )


def build_line_items(rows: Iterable[Mapping[str, Any]]) -> list[InvoiceLine]:
    """Build validated InvoiceLine objects from dictionaries or row mappings."""
    result: list[InvoiceLine] = []
    for index, row in enumerate(rows, start=1):
        try:
            result.append(
                InvoiceLine(
                    description=str(row.get("description", "")),
                    quantity=to_decimal(row.get("quantity"), field_name="quantity"),
                    unit_price=to_decimal(row.get("unit_price"), field_name="unit price"),
                )
            )
        except (ValidationError, TypeError) as exc:
            raise ValidationError(f"Invalid line item at row {index}: {exc}") from exc
    return result


# ---------------------------------------------------------------------------
# Invoice number helpers
# ---------------------------------------------------------------------------

def generate_invoice_number(year: int, sequence: int, prefix: str = "INV") -> str:
    """Generate a sequential invoice number such as INV-2026-0001."""
    if not 1 <= int(year) <= 9999:
        raise ValidationError("Year must be between 1 and 9999.")
    if int(sequence) < 1:
        raise ValidationError("Invoice sequence must be positive.")
    clean_prefix = prefix.strip().upper()
    if not re.fullmatch(r"[A-Z]{2,8}", clean_prefix):
        raise ValidationError("Invoice prefix must contain 2-8 letters.")
    return f"{clean_prefix}-{int(year):04d}-{int(sequence):04d}"


def parse_invoice_number(number: str) -> tuple[int, int]:
    """Parse the default INV-YYYY-NNNN invoice-number format."""
    match = INVOICE_NUMBER_PATTERN.fullmatch(number.strip().upper())
    if not match:
        raise ValidationError("Invoice number must use INV-YYYY-NNNN format.")
    return int(match.group(1)), int(match.group(2))


def is_valid_invoice_number(number: str) -> bool:
    """Return True when an invoice number matches the expected format."""
    try:
        parse_invoice_number(number)
    except (AttributeError, ValidationError):
        return False
    return True


def next_invoice_number(existing_numbers: Iterable[str], year: int) -> str:
    """Find the next sequence for a year based on existing invoice numbers."""
    highest = 0
    for number in existing_numbers:
        try:
            found_year, sequence = parse_invoice_number(number)
        except (AttributeError, ValidationError):
            continue
        if found_year == year:
            highest = max(highest, sequence)
    return generate_invoice_number(year, highest + 1)


# ---------------------------------------------------------------------------
# Date and due-date helpers
# ---------------------------------------------------------------------------

def parse_date(value: Any, *, field_name: str = "date") -> date:
    """Parse a date, datetime, or ISO date string."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValidationError(f"{field_name} must use YYYY-MM-DD format.") from exc
    raise ValidationError(f"{field_name} must be a date or ISO date string.")


def format_date(value: Any, fmt: str = DEFAULT_DATE_FORMAT) -> str:
    """Format a date-like value using the requested format string."""
    return parse_date(value).strftime(fmt)


def add_days(value: Any, days: int) -> date:
    """Return a date shifted by a number of calendar days."""
    return parse_date(value) + timedelta(days=int(days))


def calculate_due_date(issue_date: Any, payment_terms_days: int) -> date:
    """Calculate a due date from an issue date and payment-term duration."""
    if payment_terms_days < 0:
        raise ValidationError("Payment terms cannot be negative.")
    return add_days(issue_date, payment_terms_days)


def days_overdue(due_date: Any, *, as_of: Any = None) -> int:
    """Return the number of overdue days, or zero when not overdue."""
    due = parse_date(due_date, field_name="due date")
    today = parse_date(as_of or date.today(), field_name="as-of date")
    return max((today - due).days, 0)


def is_overdue(
    due_date: Any,
    *,
    balance_due: Any,
    as_of: Any = None,
) -> bool:
    """Check whether an invoice is past due and still has a balance."""
    return days_overdue(due_date, as_of=as_of) > 0 and to_decimal(balance_due) > 0


def date_range_contains(
    value: Any,
    start_date: Any = None,
    end_date: Any = None,
) -> bool:
    """Check whether a date falls within optional inclusive boundaries."""
    current = parse_date(value)
    if start_date is not None and current < parse_date(start_date):
        return False
    if end_date is not None and current > parse_date(end_date):
        return False
    return True


def month_start(value: Any) -> date:
    """Return the first day of the month containing the given date."""
    current = parse_date(value)
    return current.replace(day=1)


def month_end(value: Any) -> date:
    """Return the final day of the month containing the given date."""
    current = parse_date(value)
    if current.month == 12:
        next_month = date(current.year + 1, 1, 1)
    else:
        next_month = date(current.year, current.month + 1, 1)
    return next_month - timedelta(days=1)


def quarter_for_date(value: Any) -> int:
    """Return the calendar quarter number (1-4)."""
    current = parse_date(value)
    return ((current.month - 1) // 3) + 1


def quarter_start(value: Any) -> date:
    """Return the first date of the calendar quarter."""
    current = parse_date(value)
    first_month = ((current.month - 1) // 3) * 3 + 1
    return date(current.year, first_month, 1)


def previous_month_range(value: Any) -> tuple[date, date]:
    """Return the first and last dates of the month before the given date."""
    current = month_start(value)
    previous_last = current - timedelta(days=1)
    return month_start(previous_last), previous_last


# ---------------------------------------------------------------------------
# Client and invoice validation
# ---------------------------------------------------------------------------

def validate_email(email: str | None, *, required: bool = False) -> str | None:
    """Validate a simple email address and return its normalized form."""
    value = (email or "").strip()
    if not value:
        if required:
            raise ValidationError("Email address is required.")
        return None
    if len(value) > 254 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise ValidationError("Enter a valid email address.")
    return value.lower()


def validate_phone(phone: str | None, *, required: bool = False) -> str | None:
    """Validate a phone value using a permissive international format."""
    value = (phone or "").strip()
    if not value:
        if required:
            raise ValidationError("Phone number is required.")
        return None
    digits = re.sub(r"\D", "", value)
    if not 7 <= len(digits) <= 15:
        raise ValidationError("Phone number must contain 7-15 digits.")
    return value


def validate_gstin(gstin: str | None) -> str | None:
    """Validate the structure of an Indian GSTIN when one is supplied."""
    value = (gstin or "").strip().upper()
    if not value:
        return None
    if not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]", value):
        raise ValidationError("GSTIN must contain 15 valid-format characters.")
    return value


def validate_client_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalize common client fields."""
    name = str(payload.get("name", "")).strip()
    if not name:
        raise ValidationError("Client name is required.")
    if len(name) > 160:
        raise ValidationError("Client name cannot exceed 160 characters.")

    return {
        "name": name,
        "company": str(payload.get("company") or "").strip() or None,
        "email": validate_email(payload.get("email")),
        "phone": validate_phone(payload.get("phone")),
        "address": str(payload.get("address") or "").strip() or None,
        "gstin": validate_gstin(payload.get("gstin")),
    }


def validate_invoice_dates(issue_date: Any, due_date: Any) -> tuple[date, date]:
    """Validate invoice dates and return normalized date objects."""
    issued = parse_date(issue_date, field_name="issue date")
    due = parse_date(due_date, field_name="due date")
    if due < issued:
        raise ValidationError("Due date cannot be earlier than issue date.")
    return issued, due


def validate_invoice_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate common invoice header values without persisting anything."""
    invoice_number = str(payload.get("invoice_number", "")).strip().upper()
    if not is_valid_invoice_number(invoice_number):
        raise ValidationError("A valid invoice number is required.")

    issue, due = validate_invoice_dates(
        payload.get("issue_date"), payload.get("due_date")
    )
    currency = normalize_currency(payload.get("currency", DEFAULT_CURRENCY))
    tax_rate = ensure_non_negative(payload.get("tax_rate", DEFAULT_TAX_RATE), field_name="tax rate")
    discount = ensure_non_negative(payload.get("discount_amount", ZERO), field_name="discount")

    if tax_rate > ONE_HUNDRED:
        raise ValidationError("Tax rate cannot exceed 100%.")

    return {
        "invoice_number": invoice_number,
        "issue_date": issue,
        "due_date": due,
        "currency": currency,
        "tax_rate": tax_rate,
        "discount_amount": quantize_money(discount),
        "notes": str(payload.get("notes") or "").strip() or None,
        "terms": str(payload.get("terms") or "").strip() or None,
    }


# ---------------------------------------------------------------------------
# Payment models and payment operations
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Payment:
    """A recorded payment against an invoice."""

    amount: Decimal
    payment_date: date
    method: PaymentMethod = PaymentMethod.OTHER
    reference: str | None = None
    notes: str | None = None
    payment_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self) -> None:
        amount = ensure_positive(self.amount, field_name="payment amount")
        object.__setattr__(self, "amount", quantize_money(amount))
        object.__setattr__(self, "payment_date", parse_date(self.payment_date))
        if isinstance(self.method, str):
            try:
                object.__setattr__(self, "method", PaymentMethod(self.method.lower()))
            except ValueError as exc:
                raise ValidationError("Unsupported payment method.") from exc
        object.__setattr__(self, "reference", (self.reference or "").strip() or None)
        object.__setattr__(self, "notes", (self.notes or "").strip() or None)


def total_payments(payments: Iterable[Payment]) -> Decimal:
    """Return the sum of payment amounts."""
    return quantize_money(sum((p.amount for p in payments), ZERO))


def calculate_balance_due(invoice_total: Any, payments: Iterable[Payment]) -> Decimal:
    """Calculate the remaining balance after recorded payments."""
    total = ensure_non_negative(invoice_total, field_name="invoice total")
    paid = total_payments(payments)
    if paid > total:
        raise PaymentError("Recorded payments exceed the invoice total.")
    return quantize_money(total - paid)


def calculate_payment_status(
    invoice_total: Any,
    payments: Iterable[Payment],
    due_date: Any,
    *,
    as_of: Any = None,
    current_status: InvoiceStatus | str | None = None,
) -> InvoiceStatus:
    """Determine payment status while respecting draft and cancelled states."""
    if current_status is not None:
        try:
            status = InvoiceStatus(current_status)
        except ValueError as exc:
            raise ValidationError("Unknown invoice status.") from exc
        if status in {InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED}:
            return status

    total = ensure_non_negative(invoice_total, field_name="invoice total")
    paid = total_payments(payments)
    if paid > total:
        raise PaymentError("Recorded payments exceed the invoice total.")
    if paid == total and total > 0:
        return InvoiceStatus.PAID
    if paid > 0:
        return InvoiceStatus.PARTIAL
    if is_overdue(due_date, balance_due=total, as_of=as_of):
        return InvoiceStatus.OVERDUE
    return InvoiceStatus.UNPAID


def record_payment(
    invoice_total: Any,
    existing_payments: Sequence[Payment],
    payment: Payment,
) -> list[Payment]:
    """Return a new payment list after checking for overpayment."""
    current_paid = total_payments(existing_payments)
    total = ensure_non_negative(invoice_total, field_name="invoice total")
    if current_paid + payment.amount > total:
        raise PaymentError("Payment would exceed the invoice balance.")
    return [*existing_payments, payment]


def reverse_payment(
    payments: Sequence[Payment],
    payment_id: str,
) -> list[Payment]:
    """Return a payment list without the selected payment."""
    remaining = [item for item in payments if item.payment_id != payment_id]
    if len(remaining) == len(payments):
        raise PaymentError("Payment was not found.")
    return remaining


def allocate_payment_fifo(
    invoice_balances: Sequence[tuple[str, Decimal]],
    amount: Any,
) -> dict[str, Decimal]:
    """Allocate a payment across invoice balances in the supplied order."""
    remaining = ensure_positive(amount, field_name="allocation amount")
    allocations: dict[str, Decimal] = {}
    for invoice_id, raw_balance in invoice_balances:
        balance = ensure_non_negative(raw_balance, field_name="invoice balance")
        if balance == 0 or remaining == 0:
            continue
        applied = min(balance, remaining)
        allocations[str(invoice_id)] = quantize_money(applied)
        remaining = quantize_money(remaining - applied)
    if remaining > 0:
        raise PaymentError("Allocation amount exceeds the supplied invoice balances.")
    return allocations


# ---------------------------------------------------------------------------
# Invoice status and aging helpers
# ---------------------------------------------------------------------------

def normalize_invoice_status(value: str | InvoiceStatus) -> InvoiceStatus:
    """Convert a status value to InvoiceStatus."""
    try:
        return value if isinstance(value, InvoiceStatus) else InvoiceStatus(value.lower())
    except (ValueError, AttributeError) as exc:
        raise ValidationError(f"Unsupported invoice status: {value!r}") from exc


def aging_bucket(overdue_days: int) -> AgingBucket:
    """Map the number of overdue days to an accounts-receivable aging bucket."""
    days = max(int(overdue_days), 0)
    if days == 0:
        return AgingBucket.CURRENT
    if days <= 30:
        return AgingBucket.DAYS_1_TO_30
    if days <= 60:
        return AgingBucket.DAYS_31_TO_60
    if days <= 90:
        return AgingBucket.DAYS_61_TO_90
    return AgingBucket.OVER_90_DAYS


def invoice_aging(
    due_date: Any,
    balance_due: Any,
    *,
    as_of: Any = None,
) -> dict[str, Any]:
    """Return overdue days, aging bucket, and outstanding balance."""
    balance = ensure_non_negative(balance_due, field_name="balance due")
    overdue = days_overdue(due_date, as_of=as_of) if balance > 0 else 0
    return {
        "overdue_days": overdue,
        "bucket": aging_bucket(overdue).value,
        "balance_due": quantize_money(balance),
    }


def aggregate_aging(
    invoices: Iterable[Mapping[str, Any]],
    *,
    as_of: Any = None,
) -> dict[str, Decimal]:
    """Aggregate outstanding balances into aging buckets."""
    totals = {bucket.value: ZERO for bucket in AgingBucket}
    for invoice in invoices:
        balance = ensure_non_negative(invoice.get("balance_due", ZERO))
        if balance == 0:
            continue
        overdue = days_overdue(invoice.get("due_date"), as_of=as_of)
        bucket = aging_bucket(overdue)
        totals[bucket.value] += balance
    return {key: quantize_money(value) for key, value in totals.items()}


# ---------------------------------------------------------------------------
# Financial analytics
# ---------------------------------------------------------------------------

def sum_invoice_totals(invoices: Iterable[Mapping[str, Any]]) -> Decimal:
    """Sum the total_amount field from invoice-like mappings."""
    return quantize_money(
        sum((to_decimal(item.get("total_amount", ZERO)) for item in invoices), ZERO)
    )


def sum_outstanding(invoices: Iterable[Mapping[str, Any]]) -> Decimal:
    """Sum outstanding balances from invoice-like mappings."""
    return quantize_money(
        sum((to_decimal(item.get("balance_due", ZERO)) for item in invoices), ZERO)
    )


def summarize_invoices(invoices: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Build a compact summary of invoice counts and monetary totals."""
    rows = list(invoices)
    total = ZERO
    paid = ZERO
    outstanding = ZERO
    overdue = ZERO
    counts: MutableMapping[str, int] = defaultdict(int)

    for row in rows:
        status = normalize_invoice_status(row.get("status", "unpaid"))
        counts[status.value] += 1
        total += to_decimal(row.get("total_amount", ZERO))
        paid += to_decimal(row.get("amount_paid", ZERO))
        balance = to_decimal(row.get("balance_due", ZERO))
        outstanding += balance
        if status == InvoiceStatus.OVERDUE:
            overdue += balance

    return {
        "invoice_count": len(rows),
        "total_invoiced": quantize_money(total),
        "total_paid": quantize_money(paid),
        "total_outstanding": quantize_money(outstanding),
        "total_overdue": quantize_money(overdue),
        "status_counts": dict(counts),
    }


def monthwise_revenue(
    invoices: Iterable[Mapping[str, Any]],
    *,
    date_field: str = "issue_date",
    amount_field: str = "total_amount",
) -> dict[str, Decimal]:
    """Group invoice amounts by calendar month (YYYY-MM)."""
    grouped: MutableMapping[str, Decimal] = defaultdict(lambda: ZERO)
    for invoice in invoices:
        current = parse_date(invoice[date_field])
        key = current.strftime("%Y-%m")
        grouped[key] += to_decimal(invoice.get(amount_field, ZERO))
    return {key: quantize_money(value) for key, value in sorted(grouped.items())}


def client_revenue(
    invoices: Iterable[Mapping[str, Any]],
) -> dict[str, Decimal]:
    """Aggregate invoice totals by client name or client identifier."""
    grouped: MutableMapping[str, Decimal] = defaultdict(lambda: ZERO)
    for invoice in invoices:
        client = str(invoice.get("client_name") or invoice.get("client_id") or "Unknown")
        grouped[client] += to_decimal(invoice.get("total_amount", ZERO))
    return {
        key: quantize_money(value)
        for key, value in sorted(grouped.items(), key=lambda pair: pair[1], reverse=True)
    }


def payment_method_totals(
    payments: Iterable[Payment],
) -> dict[str, Decimal]:
    """Aggregate payment amounts by payment method."""
    totals: MutableMapping[str, Decimal] = defaultdict(lambda: ZERO)
    for payment in payments:
        totals[payment.method.value] += payment.amount
    return {key: quantize_money(value) for key, value in totals.items()}


def percentage_change(current: Any, previous: Any) -> Decimal | None:
    """Calculate percentage change; return None when the prior value is zero."""
    now = to_decimal(current)
    before = to_decimal(previous)
    if before == 0:
        return None
    return ((now - before) / abs(before) * ONE_HUNDRED).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def average_invoice_value(invoices: Iterable[Mapping[str, Any]]) -> Decimal:
    """Calculate average invoice value, returning zero for an empty sequence."""
    rows = list(invoices)
    if not rows:
        return ZERO
    return quantize_money(sum_invoice_totals(rows) / Decimal(len(rows)))


def top_clients(
    invoices: Iterable[Mapping[str, Any]],
    limit: int = 5,
) -> list[tuple[str, Decimal]]:
    """Return the highest-value clients up to the requested limit."""
    if limit < 1:
        raise ValidationError("Limit must be at least one.")
    totals = client_revenue(invoices)
    return list(totals.items())[:limit]


# ---------------------------------------------------------------------------
# Filtering, sorting, and pagination
# ---------------------------------------------------------------------------

def filter_invoices(
    invoices: Iterable[Mapping[str, Any]],
    *,
    status: str | None = None,
    client_id: Any = None,
    search: str | None = None,
    start_date: Any = None,
    end_date: Any = None,
    date_field: str = "issue_date",
) -> list[Mapping[str, Any]]:
    """Filter invoice mappings by status, client, text, and date boundaries."""
    if start_date is not None and end_date is not None:
        if parse_date(end_date) < parse_date(start_date):
            raise ValidationError("End date cannot be earlier than start date.")

    query = (search or "").strip().casefold()
    wanted_status = status.casefold() if status and status != "all" else None
    results: list[Mapping[str, Any]] = []

    for invoice in invoices:
        if wanted_status and str(invoice.get("status", "")).casefold() != wanted_status:
            continue
        if client_id is not None and invoice.get("client_id") != client_id:
            continue
        if query:
            haystack = " ".join(
                str(invoice.get(key, ""))
                for key in ("invoice_number", "client_name", "company")
            ).casefold()
            if query not in haystack:
                continue
        if start_date is not None or end_date is not None:
            if not date_range_contains(invoice[date_field], start_date, end_date):
                continue
        results.append(invoice)
    return results


def sort_invoices(
    invoices: Iterable[Mapping[str, Any]],
    *,
    field_name: str = "issue_date",
    descending: bool = True,
) -> list[Mapping[str, Any]]:
    """Sort invoice mappings by a selected field."""
    rows = list(invoices)
    if field_name not in rows[0] if rows else False:
        raise ValidationError(f"Cannot sort by missing field: {field_name}")
    return sorted(rows, key=lambda item: item.get(field_name), reverse=descending)


def paginate(
    items: Sequence[Any],
    *,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Return one page of items and basic pagination metadata."""
    if page < 1:
        raise ValidationError("Page number must be at least one.")
    if page_size < 1:
        raise ValidationError("Page size must be at least one.")
    total = len(items)
    pages = (total + page_size - 1) // page_size
    start = (page - 1) * page_size
    return {
        "items": list(items[start : start + page_size]),
        "page": page,
        "page_size": page_size,
        "total_items": total,
        "total_pages": pages,
        "has_previous": page > 1,
        "has_next": page < pages,
    }


# ---------------------------------------------------------------------------
# CSV import and export
# ---------------------------------------------------------------------------

INVOICE_CSV_FIELDS = (
    "invoice_number",
    "client_name",
    "issue_date",
    "due_date",
    "currency",
    "subtotal",
    "discount_amount",
    "tax_rate",
    "tax_amount",
    "total_amount",
    "amount_paid",
    "balance_due",
    "status",
)


def invoices_to_csv(invoices: Iterable[Mapping[str, Any]]) -> str:
    """Serialize invoice mappings to CSV text using stable column names."""
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=INVOICE_CSV_FIELDS, extrasaction="ignore")
    writer.writeheader()
    for invoice in invoices:
        writer.writerow({field_name: invoice.get(field_name, "") for field_name in INVOICE_CSV_FIELDS})
    return output.getvalue()


def invoices_from_csv(content: str) -> list[dict[str, str]]:
    """Parse invoice CSV text and validate that required columns exist."""
    if not content.strip():
        return []
    reader = csv.DictReader(io.StringIO(content))
    headers = set(reader.fieldnames or [])
    required = {"invoice_number", "client_name", "issue_date", "due_date", "total_amount"}
    missing = required - headers
    if missing:
        raise ImportExportError(f"CSV is missing required columns: {', '.join(sorted(missing))}")

    rows: list[dict[str, str]] = []
    for line_number, row in enumerate(reader, start=2):
        if not row.get("invoice_number", "").strip():
            raise ImportExportError(f"Invoice number is missing on CSV line {line_number}.")
        rows.append({key: value or "" for key, value in row.items() if key is not None})
    return rows


def write_csv_file(
    invoices: Iterable[Mapping[str, Any]],
    destination: str | Path,
) -> Path:
    """Write invoice records to a UTF-8 CSV file."""
    path = Path(destination)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(invoices_to_csv(invoices), encoding="utf-8", newline="")
    except OSError as exc:
        raise ImportExportError(f"Unable to write CSV file: {exc}") from exc
    return path


def read_csv_file(source: str | Path) -> list[dict[str, str]]:
    """Read and parse invoice records from a UTF-8 CSV file."""
    path = Path(source)
    try:
        return invoices_from_csv(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ImportExportError(f"Unable to read CSV file: {exc}") from exc


# ---------------------------------------------------------------------------
# JSON serialization
# ---------------------------------------------------------------------------

def _json_default(value: Any) -> Any:
    """Convert common invoice values to JSON-compatible representations."""
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if hasattr(value, "__dataclass_fields__"):
        return asdict(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def to_json(data: Any, *, indent: int = 2) -> str:
    """Serialize data with Decimal and date support."""
    try:
        return json.dumps(data, default=_json_default, indent=indent, ensure_ascii=False)
    except (TypeError, ValueError) as exc:
        raise ImportExportError(f"Unable to serialize data: {exc}") from exc


def from_json(content: str) -> Any:
    """Parse JSON content and report malformed input consistently."""
    try:
        return json.loads(content, parse_float=Decimal, parse_int=int)
    except json.JSONDecodeError as exc:
        raise ImportExportError(f"Invalid JSON at line {exc.lineno}: {exc.msg}") from exc


def invoice_to_json(invoice: Mapping[str, Any]) -> str:
    """Serialize one invoice mapping to formatted JSON."""
    return to_json(dict(invoice))


def invoice_from_json(content: str) -> dict[str, Any]:
    """Parse one invoice JSON object."""
    result = from_json(content)
    if not isinstance(result, dict):
        raise ImportExportError("Invoice JSON must contain an object.")
    return result


# ---------------------------------------------------------------------------
# Text and display helpers
# ---------------------------------------------------------------------------

def humanize_status(status: str | InvoiceStatus) -> str:
    """Convert a status token into a readable label."""
    value = normalize_invoice_status(status).value
    return value.replace("_", " ").title()


def humanize_payment_method(method: str | PaymentMethod) -> str:
    """Convert a payment method token into a readable label."""
    try:
        value = method if isinstance(method, PaymentMethod) else PaymentMethod(method.lower())
    except (ValueError, AttributeError) as exc:
        raise ValidationError("Unknown payment method.") from exc
    return value.value.replace("_", " ").title()


def truncate_text(value: Any, max_length: int = 80, suffix: str = "…") -> str:
    """Truncate a display string while preserving a configurable suffix."""
    text = str(value or "")
    if max_length < 1:
        raise ValidationError("Maximum length must be positive.")
    if len(text) <= max_length:
        return text
    if len(suffix) >= max_length:
        return suffix[:max_length]
    return text[: max_length - len(suffix)].rstrip() + suffix


def slugify(value: str) -> str:
    """Create a lowercase, hyphen-separated identifier from text."""
    normalized = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower())
    return normalized.strip("-")


def safe_filename(value: str, extension: str = "") -> str:
    """Create a filesystem-friendly filename from a user-facing label."""
    stem = slugify(value) or "invoice"
    ext = extension.strip().lstrip(".")
    return f"{stem}.{ext}" if ext else stem


def mask_email(email: str) -> str:
    """Mask the local part of an email for display in logs or summaries."""
    normalized = validate_email(email, required=True)
    assert normalized is not None
    local, domain = normalized.split("@", 1)
    if len(local) <= 2:
        visible = local[:1] + "*"
    else:
        visible = local[:2] + "*" * (len(local) - 2)
    return f"{visible}@{domain}"


def mask_phone(phone: str) -> str:
    """Mask all but the final four digits of a phone number."""
    normalized = validate_phone(phone, required=True)
    assert normalized is not None
    digits = re.sub(r"\D", "", normalized)
    return "*" * max(len(digits) - 4, 0) + digits[-4:]


# ---------------------------------------------------------------------------
# Reminder and communication helpers
# ---------------------------------------------------------------------------

def payment_reminder_context(
    invoice: Mapping[str, Any],
    *,
    as_of: Any = None,
) -> dict[str, Any]:
    """Build a factual context object for a payment reminder draft."""
    due = parse_date(invoice["due_date"])
    balance = ensure_non_negative(invoice.get("balance_due", ZERO))
    overdue = days_overdue(due, as_of=as_of)
    return {
        "invoice_number": str(invoice.get("invoice_number", "")),
        "client_name": str(invoice.get("client_name", "Client")),
        "due_date": due,
        "balance_due": balance,
        "currency": normalize_currency(invoice.get("currency", DEFAULT_CURRENCY)),
        "days_overdue": overdue,
        "is_overdue": overdue > 0 and balance > 0,
    }


def draft_payment_reminder(
    invoice: Mapping[str, Any],
    *,
    tone: str = "professional",
    as_of: Any = None,
) -> str:
    """Create a concise reminder draft using only supplied invoice data."""
    context = payment_reminder_context(invoice, as_of=as_of)
    if context["balance_due"] <= 0:
        raise PaymentError("A reminder cannot be drafted for a fully paid invoice.")

    tone_key = tone.strip().lower()
    greetings = {
        "friendly": "Hi {client},",
        "professional": "Dear {client},",
        "firm": "Hello {client},",
    }
    closings = {
        "friendly": "Please let us know if you have already made the payment. Thank you!",
        "professional": "Kindly let us know once the payment has been completed. Thank you.",
        "firm": "Please arrange payment promptly or contact us if there is an issue.",
    }
    if tone_key not in greetings:
        raise ValidationError("Tone must be friendly, professional, or firm.")

    amount = format_currency(context["balance_due"], context["currency"], include_code=True)
    due_text = format_date(context["due_date"])
    overdue_text = (
        f" The invoice is {context['days_overdue']} day(s) overdue."
        if context["is_overdue"]
        else ""
    )
    return (
        f"{greetings[tone_key].format(client=context['client_name'])}\n\n"
        f"This is a reminder that invoice {context['invoice_number']} has an "
        f"outstanding balance of {amount}, due on {due_text}.{overdue_text}\n\n"
        f"{closings[tone_key]}"
    )


# ---------------------------------------------------------------------------
# Audit and change tracking helpers
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ChangeRecord:
    """A simple immutable record describing a field change."""

    field_name: str
    old_value: Any
    new_value: Any
    changed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def compare_mappings(
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    *,
    ignored_fields: Iterable[str] = (),
) -> list[ChangeRecord]:
    """Return field-level differences between two mappings."""
    ignored = set(ignored_fields)
    changes: list[ChangeRecord] = []
    for key in sorted(set(old) | set(new)):
        if key in ignored:
            continue
        before = old.get(key)
        after = new.get(key)
        if before != after:
            changes.append(ChangeRecord(key, before, after))
    return changes


def summarize_changes(changes: Iterable[ChangeRecord]) -> str:
    """Render a compact human-readable summary of field changes."""
    rows = list(changes)
    if not rows:
        return "No changes detected."
    return "\n".join(
        f"{item.field_name}: {item.old_value!r} -> {item.new_value!r}"
        for item in rows
    )


# ---------------------------------------------------------------------------
# Reconciliation helpers
# ---------------------------------------------------------------------------

def reconcile_paid_amount(
    invoice_total: Any,
    payments: Iterable[Payment],
) -> dict[str, Decimal]:
    """Compare the invoice's expected total with its payment records."""
    total = ensure_non_negative(invoice_total, field_name="invoice total")
    paid = total_payments(payments)
    difference = quantize_money(total - paid)
    return {
        "invoice_total": quantize_money(total),
        "recorded_payments": paid,
        "balance_due": max(difference, ZERO),
        "overpayment": max(-difference, ZERO),
    }


def find_duplicate_references(payments: Iterable[Payment]) -> list[str]:
    """Return payment reference strings that appear more than once."""
    counts: MutableMapping[str, int] = defaultdict(int)
    for payment in payments:
        if payment.reference:
            counts[payment.reference.casefold()] += 1
    return sorted(reference for reference, count in counts.items() if count > 1)


def reconcile_payment_dates(
    payments: Iterable[Payment],
    *,
    invoice_issue_date: Any,
) -> list[Payment]:
    """Reject payments dated before the invoice issue date."""
    issue = parse_date(invoice_issue_date)
    invalid = [p for p in payments if p.payment_date < issue]
    if invalid:
        raise PaymentError("A payment date cannot be earlier than the invoice issue date.")
    return list(payments)


# ---------------------------------------------------------------------------
# Small convenience builders
# ---------------------------------------------------------------------------

def make_invoice_record(
    *,
    invoice_number: str,
    client_name: str,
    issue_date: Any,
    due_date: Any,
    items: Sequence[InvoiceLine],
    currency: str = DEFAULT_CURRENCY,
    discount: Any = ZERO,
    tax_rate: Any = DEFAULT_TAX_RATE,
    status: InvoiceStatus = InvoiceStatus.DRAFT,
) -> dict[str, Any]:
    """Build a validated in-memory invoice record."""
    header = validate_invoice_payload(
        {
            "invoice_number": invoice_number,
            "issue_date": issue_date,
            "due_date": due_date,
            "currency": currency,
            "discount_amount": discount,
            "tax_rate": tax_rate,
        }
    )
    client = str(client_name).strip()
    if not client:
        raise ValidationError("Client name is required.")
    totals = calculate_invoice_totals(
        items,
        discount=header["discount_amount"],
        tax_rate=header["tax_rate"],
    )
    return {
        **header,
        "client_name": client,
        "items": [item.to_dict() for item in items],
        "subtotal": totals.subtotal,
        "discount_amount": totals.discount,
        "tax_rate": totals.tax_rate,
        "tax_amount": totals.tax_amount,
        "total_amount": totals.total,
        "amount_paid": ZERO,
        "balance_due": totals.total,
        "status": normalize_invoice_status(status).value,
    }


def clone_invoice_record(
    invoice: Mapping[str, Any],
    *,
    new_invoice_number: str,
    new_issue_date: Any = None,
    new_due_date: Any = None,
) -> dict[str, Any]:
    """Create a draft-like copy with a new number and no payment history."""
    copied = dict(invoice)
    copied["invoice_number"] = new_invoice_number
    if new_issue_date is not None:
        copied["issue_date"] = parse_date(new_issue_date)
    if new_due_date is not None:
        copied["due_date"] = parse_date(new_due_date)
    validate_invoice_dates(copied["issue_date"], copied["due_date"])
    copied["amount_paid"] = ZERO
    copied["balance_due"] = to_decimal(copied.get("total_amount", ZERO))
    copied["status"] = InvoiceStatus.DRAFT.value
    copied.pop("id", None)
    copied.pop("created_at", None)
    copied.pop("updated_at", None)
    return copied


# ---------------------------------------------------------------------------
# Iterable helpers
# ---------------------------------------------------------------------------

def chunked(items: Iterable[Any], size: int) -> Iterator[list[Any]]:
    """Yield an iterable in lists containing at most size elements."""
    if size < 1:
        raise ValidationError("Chunk size must be at least one.")
    chunk: list[Any] = []
    for item in items:
        chunk.append(item)
        if len(chunk) == size:
            yield chunk
            chunk = []
    if chunk:
        yield chunk


def unique_by(
    items: Iterable[Any],
    key_function,
) -> list[Any]:
    """Return the first item for each distinct key produced by key_function."""
    seen: set[Any] = set()
    result: list[Any] = []
    for item in items:
        key = key_function(item)
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def index_by(
    items: Iterable[Mapping[str, Any]],
    field_name: str,
) -> dict[Any, Mapping[str, Any]]:
    """Index mappings by a selected field, rejecting duplicate keys."""
    result: dict[Any, Mapping[str, Any]] = {}
    for item in items:
        if field_name not in item:
            raise ValidationError(f"Missing index field: {field_name}")
        key = item[field_name]
        if key in result:
            raise ValidationError(f"Duplicate value for index field {field_name}: {key!r}")
        result[key] = item
    return result


# ---------------------------------------------------------------------------
# Lightweight reporting
# ---------------------------------------------------------------------------

def build_invoice_report(
    invoices: Iterable[Mapping[str, Any]],
    *,
    as_of: Any = None,
) -> dict[str, Any]:
    """Build a report containing totals, status counts, and aging amounts."""
    rows = list(invoices)
    summary = summarize_invoices(rows)
    aging_rows = [
        {
            "due_date": row.get("due_date"),
            "balance_due": row.get("balance_due", ZERO),
        }
        for row in rows
    ]
    summary["aging"] = aggregate_aging(aging_rows, as_of=as_of)
    summary["average_invoice_value"] = average_invoice_value(rows)
    summary["top_clients"] = top_clients(rows, limit=5)
    summary["generated_at"] = datetime.now(timezone.utc)
    return summary


def report_to_text(report: Mapping[str, Any]) -> str:
    """Render a compact plain-text financial report."""
    lines = [
        "INVOICE FINANCIAL SUMMARY",
        "=" * 26,
        f"Invoice count: {report.get('invoice_count', 0)}",
        f"Total invoiced: {format_currency(report.get('total_invoiced', ZERO))}",
        f"Total paid: {format_currency(report.get('total_paid', ZERO))}",
        f"Outstanding: {format_currency(report.get('total_outstanding', ZERO))}",
        f"Overdue: {format_currency(report.get('total_overdue', ZERO))}",
        f"Average invoice: {format_currency(report.get('average_invoice_value', ZERO))}",
        "",
        "AGING",
        "-" * 26,
    ]
    for bucket, amount in report.get("aging", {}).items():
        lines.append(f"{bucket}: {format_currency(amount)}")
    lines.extend(["", "TOP CLIENTS", "-" * 26])
    for name, amount in report.get("top_clients", []):
        lines.append(f"{name}: {format_currency(amount)}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

__all__ = [
    "AgingBucket",
    "CalculationError",
    "ChangeRecord",
    "DEFAULT_CURRENCY",
    "DEFAULT_TAX_RATE",
    "INVOICE_CSV_FIELDS",
    "ImportExportError",
    "InvoiceLine",
    "InvoiceStatus",
    "InvoiceTotals",
    "InvoiceUtilityError",
    "Payment",
    "PaymentError",
    "PaymentMethod",
    "ValidationError",
    "add_days",
    "add_tax",
    "aggregate_aging",
    "aging_bucket",
    "allocate_payment_fifo",
    "apply_fixed_discount",
    "apply_percentage_discount",
    "average_invoice_value",
    "build_invoice_report",
    "build_line_items",
    "calculate_balance_due",
    "calculate_due_date",
    "calculate_invoice_totals",
    "calculate_payment_status",
    "calculate_percentage",
    "calculate_subtotal",
    "chunked",
    "client_revenue",
    "clone_invoice_record",
    "compare_mappings",
    "convert_currency_amount",
    "date_range_contains",
    "days_overdue",
    "draft_payment_reminder",
    "ensure_non_negative",
    "ensure_positive",
    "filter_invoices",
    "find_duplicate_references",
    "format_currency",
    "format_date",
    "format_decimal",
    "from_json",
    "generate_invoice_number",
    "humanize_payment_method",
    "humanize_status",
    "index_by",
    "invoice_aging",
    "invoice_from_json",
    "invoice_to_json",
    "invoices_from_csv",
    "invoices_to_csv",
    "is_overdue",
    "is_valid_invoice_number",
    "make_invoice_record",
    "mask_email",
    "mask_phone",
    "month_end",
    "month_start",
    "monthwise_revenue",
    "next_invoice_number",
    "normalize_currency",
    "normalize_invoice_status",
    "paginate",
    "parse_date",
    "parse_invoice_number",
    "payment_method_totals",
    "payment_reminder_context",
    "percentage_change",
    "previous_month_range",
    "quarter_for_date",
    "quarter_start",
    "quantize_money",
    "read_csv_file",
    "reconcile_paid_amount",
    "reconcile_payment_dates",
    "record_payment",
    "report_to_text",
    "reverse_payment",
    "safe_filename",
    "slugify",
    "sort_invoices",
    "split_tax",
    "summarize_changes",
    "summarize_invoices",
    "sum_invoice_totals",
    "sum_outstanding",
    "to_decimal",
    "to_json",
    "top_clients",
    "total_payments",
    "truncate_text",
    "unique_by",
    "validate_client_payload",
    "validate_email",
    "validate_gstin",
    "validate_invoice_dates",
    "validate_invoice_payload",
    "validate_phone",
    "write_csv_file",
]


if __name__ == "__main__":
    # A small smoke test that can be run directly:
    #     python backend/invoice_utilities.py
    sample_items = [
        InvoiceLine("Website development", Decimal("1"), Decimal("15000")),
        InvoiceLine("Maintenance", Decimal("2"), Decimal("2500")),
    ]
    sample_totals = calculate_invoice_totals(
        sample_items,
        discount=Decimal("500"),
        tax_rate=Decimal("18"),
    )
    print("SmartInvoice AI utility toolkit")
    print(f"Subtotal: {format_currency(sample_totals.subtotal)}")
    print(f"Tax: {format_currency(sample_totals.tax_amount)}")
    print(f"Total: {format_currency(sample_totals.total)}")
    print("Smoke test completed successfully.")
# ---------------------------------------------------------------------------
# Optional standard-library tests
# Run with: python -m unittest backend.invoice_utilities
# ---------------------------------------------------------------------------

import unittest


class TestMoneyUtilities(unittest.TestCase):
    def test_decimal_conversion_avoids_float_artifacts(self):
        self.assertEqual(to_decimal(0.1) + to_decimal(0.2), Decimal("0.3"))

    def test_money_rounding_is_half_up(self):
        self.assertEqual(quantize_money("1.005"), Decimal("1.01"))

    def test_negative_amount_is_rejected(self):
        with self.assertRaises(ValidationError):
            ensure_non_negative("-1")

    def test_percentage_calculation(self):
        self.assertEqual(calculate_percentage("1000", "18"), Decimal("180.00"))

    def test_tax_inclusive_split(self):
        base, tax = split_tax("118", "18")
        self.assertEqual(base, Decimal("100.00"))
        self.assertEqual(tax, Decimal("18.00"))

    def test_tax_addition(self):
        tax, total = add_tax("100", "18")
        self.assertEqual(tax, Decimal("18.00"))
        self.assertEqual(total, Decimal("118.00"))


class TestInvoiceCalculations(unittest.TestCase):
    def setUp(self):
        self.items = [
            InvoiceLine("Design", Decimal("2"), Decimal("100")),
            InvoiceLine("Development", Decimal("1"), Decimal("500")),
        ]

    def test_line_total(self):
        self.assertEqual(self.items[0].line_total, Decimal("200.00"))

    def test_subtotal(self):
        self.assertEqual(calculate_subtotal(self.items), Decimal("700.00"))

    def test_invoice_total(self):
        totals = calculate_invoice_totals(self.items, discount="100", tax_rate="18")
        self.assertEqual(totals.subtotal, Decimal("700.00"))
        self.assertEqual(totals.taxable_amount, Decimal("600.00"))
        self.assertEqual(totals.tax_amount, Decimal("108.00"))
        self.assertEqual(totals.total, Decimal("708.00"))

    def test_discount_cannot_exceed_subtotal(self):
        with self.assertRaises(CalculationError):
            calculate_invoice_totals(self.items, discount="701")

    def test_invoice_requires_items(self):
        with self.assertRaises(CalculationError):
            calculate_invoice_totals([])


class TestInvoiceNumbers(unittest.TestCase):
    def test_generate_invoice_number(self):
        self.assertEqual(generate_invoice_number(2026, 7), "INV-2026-0007")

    def test_parse_invoice_number(self):
        self.assertEqual(parse_invoice_number("INV-2026-0012"), (2026, 12))

    def test_invalid_invoice_number(self):
        self.assertFalse(is_valid_invoice_number("BILL-2026-12"))

    def test_next_invoice_number(self):
        numbers = ["INV-2026-0001", "INV-2026-0003", "INV-2025-0010"]
        self.assertEqual(next_invoice_number(numbers, 2026), "INV-2026-0004")


class TestDateUtilities(unittest.TestCase):
    def test_due_date(self):
        self.assertEqual(calculate_due_date("2026-01-01", 15), date(2026, 1, 16))

    def test_days_overdue(self):
        self.assertEqual(days_overdue("2026-01-01", as_of="2026-01-11"), 10)

    def test_not_overdue(self):
        self.assertEqual(days_overdue("2026-01-11", as_of="2026-01-01"), 0)

    def test_date_range(self):
        self.assertTrue(date_range_contains("2026-05-10", "2026-05-01", "2026-05-31"))
        self.assertFalse(date_range_contains("2026-06-01", "2026-05-01", "2026-05-31"))

    def test_quarter(self):
        self.assertEqual(quarter_for_date("2026-08-12"), 3)
        self.assertEqual(quarter_start("2026-08-12"), date(2026, 7, 1))


class TestValidation(unittest.TestCase):
    def test_email_normalization(self):
        self.assertEqual(validate_email("TEST@EXAMPLE.COM"), "test@example.com")

    def test_invalid_email(self):
        with self.assertRaises(ValidationError):
            validate_email("not-an-email", required=True)

    def test_phone_validation(self):
        self.assertEqual(validate_phone("+91 98765 43210"), "+91 98765 43210")

    def test_gstin_format(self):
        self.assertEqual(validate_gstin("22AAAAA0000A1Z5"), "22AAAAA0000A1Z5")

    def test_due_date_before_issue_date(self):
        with self.assertRaises(ValidationError):
            validate_invoice_dates("2026-02-10", "2026-02-01")


class TestPayments(unittest.TestCase):
    def setUp(self):
        self.payment = Payment(
            amount=Decimal("40"),
            payment_date=date(2026, 1, 10),
            method=PaymentMethod.UPI,
            reference="UPI-001",
        )

    def test_payment_total(self):
        self.assertEqual(total_payments([self.payment]), Decimal("40.00"))

    def test_balance_due(self):
        self.assertEqual(calculate_balance_due("100", [self.payment]), Decimal("60.00"))

    def test_overpayment_rejected(self):
        with self.assertRaises(PaymentError):
            record_payment("100", [self.payment], Payment("70", date(2026, 1, 11)))

    def test_payment_status_partial(self):
        status = calculate_payment_status(
            "100", [self.payment], "2026-02-01", as_of="2026-01-20"
        )
        self.assertEqual(status, InvoiceStatus.PARTIAL)

    def test_reverse_payment(self):
        self.assertEqual(reverse_payment([self.payment], self.payment.payment_id), [])


class TestAgingAndAnalytics(unittest.TestCase):
    def test_aging_bucket_edges(self):
        self.assertEqual(aging_bucket(0), AgingBucket.CURRENT)
        self.assertEqual(aging_bucket(30), AgingBucket.DAYS_1_TO_30)
        self.assertEqual(aging_bucket(31), AgingBucket.DAYS_31_TO_60)
        self.assertEqual(aging_bucket(61), AgingBucket.DAYS_61_TO_90)
        self.assertEqual(aging_bucket(91), AgingBucket.OVER_90_DAYS)

    def test_percentage_change(self):
        self.assertEqual(percentage_change("120", "100"), Decimal("20.00"))

    def test_percentage_change_zero_previous(self):
        self.assertIsNone(percentage_change("120", "0"))

    def test_monthwise_revenue(self):
        rows = [
            {"issue_date": "2026-01-05", "total_amount": "100"},
            {"issue_date": "2026-01-20", "total_amount": "50"},
            {"issue_date": "2026-02-01", "total_amount": "25"},
        ]
        result = monthwise_revenue(rows)
        self.assertEqual(result["2026-01"], Decimal("150.00"))
        self.assertEqual(result["2026-02"], Decimal("25.00"))


class TestImportExport(unittest.TestCase):
    def test_csv_round_trip(self):
        rows = [{
            "invoice_number": "INV-2026-0001",
            "client_name": "Example Client",
            "issue_date": "2026-01-01",
            "due_date": "2026-01-15",
            "total_amount": "100.00",
        }]
        parsed = invoices_from_csv(invoices_to_csv(rows))
        self.assertEqual(parsed[0]["invoice_number"], "INV-2026-0001")

    def test_json_round_trip_decimal(self):
        payload = {"amount": Decimal("12.50"), "date": date(2026, 1, 1)}
        restored = from_json(to_json(payload))
        self.assertEqual(restored["amount"], "12.50")
        self.assertEqual(restored["date"], "2026-01-01")

    def test_invalid_csv_headers(self):
        with self.assertRaises(ImportExportError):
            invoices_from_csv("name,total\nA,10\n")


class TestCollections(unittest.TestCase):
    def test_pagination(self):
        result = paginate(list(range(25)), page=2, page_size=10)
        self.assertEqual(result["items"], list(range(10, 20)))
        self.assertTrue(result["has_previous"])
        self.assertTrue(result["has_next"])

    def test_chunked(self):
        self.assertEqual(list(chunked(range(5), 2)), [[0, 1], [2, 3], [4]])

    def test_unique_by(self):
        rows = [{"id": 1}, {"id": 1}, {"id": 2}]
        self.assertEqual(unique_by(rows, lambda row: row["id"]), [rows[0], rows[2]])


if __name__ == "__main__":
    unittest.main()
