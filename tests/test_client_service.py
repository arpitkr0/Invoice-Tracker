"""Tests for client_service CRUD, GSTIN, search, billing history, and safe deletion."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import pytest

from backend.client_service import (
    create_client,
    delete_client,
    get_client,
    get_client_billing_summary,
    list_clients,
    update_client,
)
from backend.invoice_service import create_invoice, delete_invoice
from backend.payment_service import record_payment
from backend.schemas import (
    ClientCreate,
    ClientUpdate,
    InvoiceCreate,
    InvoiceItemCreate,
    PaymentCreate,
    PaymentMethod,
)


def test_client_crud_with_gstin_and_isolation(db_session, user_a, user_b):
    client = create_client(
        db_session,
        user_a.id,
        ClientCreate(
            name="Northstar Corp",
            company="Northstar FinTech Pvt Ltd",
            email="ap@northstar.in",
            phone="+91 98201 44120",
            address="BKC, Mumbai",
            tax_id="27AABCU9603R1ZM",
            payment_terms_days=14,
        ),
    )
    db_session.commit()

    assert client.tax_id == "27AABCU9603R1ZM"
    assert len(list_clients(db_session, user_a.id, search="Northstar")) == 1
    assert len(list_clients(db_session, user_b.id)) == 0
    assert get_client(db_session, user_b.id, client.id) is None

    updated = update_client(
        db_session,
        user_a.id,
        client.id,
        ClientUpdate(
            name="Northstar Holdings",
            company="Northstar",
            email="billing@northstar.in",
            phone="+91 98201 99999",
            address="Lower Parel, Mumbai",
            tax_id=None,
            payment_terms_days=30,
        ),
    )
    assert updated.name == "Northstar Holdings"
    assert updated.payment_terms_days == 30
    assert updated.tax_id is None

    delete_client(db_session, user_a.id, client.id)
    assert list_clients(db_session, user_a.id) == []


def test_safe_client_delete_and_billing_summary_with_payments(db_session, user_a):
    client = create_client(
        db_session,
        user_a.id,
        ClientCreate(name="Acme Labs", email="billing@acme.in"),
    )
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=14),
            items=[InvoiceItemCreate(description="Audit", quantity=Decimal("2"), unit_price=Decimal("250"))],
        ),
    )
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("200.00"),
            payment_date=date.today(),
            payment_method=PaymentMethod.UPI,
            reference="UPI-123",
        ),
    )
    db_session.commit()

    summary = get_client_billing_summary(db_session, user_a.id, client.id)
    assert summary["invoice_count"] == 1
    assert summary["total_billed"] == 500.0
    assert summary["total_paid"] == 200.0
    assert summary["outstanding_balance"] == 300.0
    assert len(summary["invoices"]) == 1
    assert len(summary["payments"]) == 1

    with pytest.raises(ValueError, match="existing invoices"):
        delete_client(db_session, user_a.id, client.id)

    # Removing invoice + payment allows safe deletion
    delete_invoice(db_session, user_a.id, inv.id, allow_cascade_payments=True)
    delete_client(db_session, user_a.id, client.id)
    assert list_clients(db_session, user_a.id) == []
