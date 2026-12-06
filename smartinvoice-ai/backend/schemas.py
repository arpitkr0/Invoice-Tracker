"""Pydantic v2 validation schemas and domain enums for SmartInvoice AI."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def _validate_email_format(value: str) -> str:
    cleaned = value.strip()
    if not EMAIL_REGEX.match(cleaned):
        raise ValueError("Please enter a valid email address.")
    return cleaned.lower()


class InvoiceStatus(str, Enum):
    """Supported lifecycle statuses for invoices."""

    DRAFT = "draft"
    UNPAID = "unpaid"
    PARTIAL = "partial"
    PAID = "paid"
    OVERDUE = "overdue"
    CANCELLED = "cancelled"


class PaymentMethod(str, Enum):
    """Supported payment methods."""

    CASH = "cash"
    UPI = "upi"
    BANK_TRANSFER = "bank_transfer"
    CARD = "card"
    CREDIT_CARD = "credit_card"
    PAYPAL = "paypal"
    CHECK = "check"
    OTHER = "other"


# ---------------------------------------------------------------------------
# User / Auth Schemas
# ---------------------------------------------------------------------------


class UserCreate(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    full_name: str = Field(..., min_length=2, max_length=150)
    password: str = Field(..., min_length=6, max_length=128)
    business_name: Optional[str] = Field(default=None, max_length=200)
    default_currency: str = Field(default="INR", min_length=3, max_length=10)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email_format(v)

    @field_validator("full_name")
    @classmethod
    def check_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Full name cannot be empty.")
        return cleaned


class UserLogin(BaseModel):
    email: str
    password: str = Field(..., min_length=1)

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email_format(v)


class UserProfileUpdate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    business_name: Optional[str] = Field(default=None, max_length=200)
    business_address: Optional[str] = Field(default=None, max_length=1000)
    business_email: Optional[str] = Field(default=None, max_length=255)
    business_phone: Optional[str] = Field(default=None, max_length=50)
    tax_id: Optional[str] = Field(default=None, max_length=100)
    default_currency: str = Field(default="INR", min_length=3, max_length=10)

    @field_validator("business_email")
    @classmethod
    def check_business_email(cls, v: Optional[str]) -> Optional[str]:
        if v is None or not v.strip():
            return None
        return _validate_email_format(v)


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    business_name: Optional[str] = None
    business_address: Optional[str] = None
    business_email: Optional[str] = None
    business_phone: Optional[str] = None
    tax_id: Optional[str] = None
    default_currency: str
    is_active: bool
    created_at: datetime


# ---------------------------------------------------------------------------
# Client Schemas
# ---------------------------------------------------------------------------


class ClientCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    company: Optional[str] = Field(default=None, max_length=200)
    email: str = Field(..., max_length=255)
    phone: Optional[str] = Field(default=None, max_length=50)
    address: Optional[str] = Field(default=None, max_length=1000)
    tax_id: Optional[str] = Field(default=None, max_length=100)
    payment_terms_days: int = Field(default=14, ge=0, le=365)
    notes: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Client name must be at least 2 characters.")
        return cleaned

    @field_validator("email")
    @classmethod
    def check_email(cls, v: str) -> str:
        return _validate_email_format(v)


class ClientUpdate(ClientCreate):
    pass


class ClientRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    name: str
    company: Optional[str] = None
    email: str
    phone: Optional[str] = None
    address: Optional[str] = None
    tax_id: Optional[str] = None
    payment_terms_days: int
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Invoice & Line Item Schemas
# ---------------------------------------------------------------------------


class InvoiceItemCreate(BaseModel):
    description: str = Field(..., min_length=1, max_length=500)
    quantity: Decimal = Field(..., gt=Decimal("0"))
    unit_price: Decimal = Field(..., ge=Decimal("0"))

    @field_validator("description")
    @classmethod
    def clean_description(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Item description cannot be empty.")
        return cleaned


class InvoiceItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    invoice_id: int
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal


class InvoiceCreate(BaseModel):
    client_id: int = Field(..., gt=0)
    invoice_number: Optional[str] = Field(default=None, max_length=50)
    issue_date: date
    due_date: date
    currency: str = Field(default="INR", min_length=3, max_length=10)
    tax_rate: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"), le=Decimal("100"))
    discount_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    status: InvoiceStatus = Field(default=InvoiceStatus.UNPAID)
    notes: Optional[str] = Field(default=None, max_length=2000)
    terms: Optional[str] = Field(default=None, max_length=2000)
    items: List[InvoiceItemCreate] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_dates_and_discount(self) -> "InvoiceCreate":
        if self.due_date < self.issue_date:
            raise ValueError("Due date cannot be earlier than issue date.")
        subtotal = sum(item.quantity * item.unit_price for item in self.items)
        if self.discount_amount > subtotal:
            raise ValueError("Discount amount cannot exceed invoice subtotal.")
        return self


class InvoiceUpdate(BaseModel):
    client_id: int = Field(..., gt=0)
    issue_date: date
    due_date: date
    currency: str = Field(default="INR", min_length=3, max_length=10)
    tax_rate: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"), le=Decimal("100"))
    discount_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    status: Optional[InvoiceStatus] = None
    notes: Optional[str] = Field(default=None, max_length=2000)
    terms: Optional[str] = Field(default=None, max_length=2000)
    items: List[InvoiceItemCreate] = Field(..., min_length=1)

    @model_validator(mode="after")
    def validate_dates_and_discount(self) -> "InvoiceUpdate":
        if self.due_date < self.issue_date:
            raise ValueError("Due date cannot be earlier than issue date.")
        subtotal = sum(item.quantity * item.unit_price for item in self.items)
        if self.discount_amount > subtotal:
            raise ValueError("Discount amount cannot exceed invoice subtotal.")
        return self


class InvoiceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    client_id: int
    invoice_number: str
    status: str
    issue_date: date
    due_date: date
    currency: str
    subtotal: Decimal
    tax_rate: Decimal
    tax_amount: Decimal
    discount_amount: Decimal
    total_amount: Decimal
    amount_paid: Decimal
    notes: Optional[str] = None
    terms: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    items: List[InvoiceItemRead] = []


# ---------------------------------------------------------------------------
# Payment Schemas
# ---------------------------------------------------------------------------


class PaymentCreate(BaseModel):
    invoice_id: int = Field(..., gt=0)
    amount: Decimal = Field(..., gt=Decimal("0"))
    payment_date: date
    payment_method: PaymentMethod = Field(default=PaymentMethod.BANK_TRANSFER)
    reference: Optional[str] = Field(default=None, max_length=120)
    notes: Optional[str] = Field(default=None, max_length=1000)


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    invoice_id: int
    amount: Decimal
    payment_date: date
    payment_method: str
    reference: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime


# ---------------------------------------------------------------------------
# GenAI Structured Output Schemas
# ---------------------------------------------------------------------------


class NLInvoiceItemExtract(BaseModel):
    """Single line item extracted from natural language."""

    description: str = Field(..., min_length=1, max_length=500)
    quantity: Decimal = Field(default=Decimal("1"), gt=Decimal("0"))
    unit_price: Decimal = Field(..., ge=Decimal("0"))


class NLInvoiceExtraction(BaseModel):
    """Structured schema enforced for Gemini NL invoice extraction."""

    client_name: str = Field(..., min_length=1, max_length=200)
    items: List[NLInvoiceItemExtract] = Field(..., min_length=1)
    due_in_days: Optional[int] = Field(default=None, ge=0, le=365)
    due_date: Optional[date] = None
    tax_rate: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"), le=Decimal("100"))
    discount_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    currency: str = Field(default="INR", min_length=3, max_length=10)
    notes: Optional[str] = Field(default=None, max_length=2000)
    terms: Optional[str] = Field(default=None, max_length=2000)

    @field_validator("client_name")
    @classmethod
    def clean_client_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Client name cannot be empty.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, v: str) -> str:
        cleaned = v.strip().upper()
        if cleaned in {"RS", "RS.", "INR", "RUPEE", "RUPEES", "₹"}:
            return "INR"
        return cleaned[:10]


class ReminderEmailOutput(BaseModel):
    """Validated payment reminder email output."""

    subject: str = Field(..., min_length=3, max_length=250)
    body: str = Field(..., min_length=10, max_length=5000)

