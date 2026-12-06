"""Tests for ReportLab PDF invoice generation."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from backend.client_service import create_client
from backend.invoice_service import create_invoice, get_invoice
from backend.payment_service import record_payment
from backend.pdf_service import generate_invoice_pdf
from backend.schemas import (
    ClientCreate,
    InvoiceCreate,
    InvoiceItemCreate,
    PaymentCreate,
    PaymentMethod,
)


def test_generate_invoice_pdf_returns_valid_pdf_with_special_chars_and_payments(db_session, user_a):
    client = create_client(
        db_session,
        user_a.id,
        ClientCreate(
            name="Orion & Co",
            company="Orion Systems <India>",
            email="ap@orion.in",
        ),
    )
    created = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=14),
            currency="INR",
            tax_rate=Decimal("18.0"),
            discount_amount=Decimal("200.00"),
            items=[
                InvoiceItemCreate(
                    description="Cloud Architecture & Security Audit",
                    quantity=Decimal("1"),
                    unit_price=Decimal("2000"),
                )
            ],
            notes="Thank you for your business!",
            terms="Net 14 days via NEFT/UPI.",
        ),
    )
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=created.id,
            amount=Decimal("500.00"),
            payment_date=date.today(),
            payment_method=PaymentMethod.UPI,
            reference="UTR-99210",
        ),
    )

    loaded = get_invoice(db_session, user_a.id, created.id)
    pdf_bytes = generate_invoice_pdf(loaded, issuer=user_a)

    assert isinstance(pdf_bytes, bytes)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1200
