"""Tests for invoice_service calculations, filtering, payment preservation, and deletion."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import pytest

from backend.client_service import create_client
from backend.invoice_service import (
    create_invoice,
    delete_invoice,
    get_invoice,
    list_invoices,
    refresh_overdue_statuses,
    update_invoice,
)
from backend.payment_service import record_payment
from backend.schemas import (
    ClientCreate,
    InvoiceCreate,
    InvoiceItemCreate,
    InvoiceStatus,
    InvoiceUpdate,
    PaymentCreate,
    PaymentMethod,
)


def test_invoice_totals_and_auto_numbering(db_session, user_a):
    client = create_client(
        db_session, user_a.id, ClientCreate(name="Nova AI", email="ap@nova.ai")
    )
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date(2026, 5, 1),
            due_date=date(2026, 5, 15),
            currency="INR",
            tax_rate=Decimal("10.00"),
            discount_amount=Decimal("50.00"),
            items=[
                InvoiceItemCreate(description="Backend API", quantity=Decimal("10"), unit_price=Decimal("100")),
                InvoiceItemCreate(description="QA", quantity=Decimal("1"), unit_price=Decimal("250")),
            ],
        ),
    )
    db_session.commit()

    assert inv.invoice_number == "INV-2026-0001"
    assert inv.subtotal == Decimal("1250.00")
    assert inv.tax_amount == Decimal("120.00")
    assert inv.total_amount == Decimal("1320.00")
    assert inv.balance_due == Decimal("1320.00")


def test_overdue_detection_and_update(db_session, user_a):
    client = create_client(
        db_session, user_a.id, ClientCreate(name="Beta Co", email="ap@beta.co")
    )
    past_due = date.today() - timedelta(days=5)
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=past_due - timedelta(days=14),
            due_date=past_due,
            status=InvoiceStatus.UNPAID,
            items=[InvoiceItemCreate(description="Design", quantity=Decimal("1"), unit_price=Decimal("600"))],
        ),
    )
    assert inv.status == "overdue"

    updated = update_invoice(
        db_session,
        user_a.id,
        inv.id,
        InvoiceUpdate(
            client_id=client.id,
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=10),
            items=[InvoiceItemCreate(description="Design v2", quantity=Decimal("1"), unit_price=Decimal("750"))],
        ),
    )
    assert updated.total_amount == Decimal("750.00")
    assert updated.status == "unpaid"

    updated_count = refresh_overdue_statuses(db_session, user_a.id, as_of=date.today() + timedelta(days=20))
    assert updated_count == 1
    refreshed = get_invoice(db_session, user_a.id, inv.id)
    assert refreshed.status == "overdue"
    assert len(list_invoices(db_session, user_a.id, status="overdue")) == 1


def test_filter_by_client_date_status_search_and_delete(db_session, user_a):
    c1 = create_client(db_session, user_a.id, ClientCreate(name="Alpha Corp", email="a@alpha.in"))
    c2 = create_client(db_session, user_a.id, ClientCreate(name="Omega Tech", email="o@omega.in"))

    inv1 = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=c1.id,
            issue_date=date(2026, 1, 10),
            due_date=date(2026, 1, 25),
            items=[InvoiceItemCreate(description="Sprint 1", quantity=Decimal("1"), unit_price=Decimal("1000"))],
        ),
    )
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv1.id,
            amount=Decimal("1000.00"),
            payment_date=date(2026, 1, 20),
            payment_method=PaymentMethod.UPI,
        ),
    )
    inv2 = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=c2.id,
            issue_date=date(2026, 3, 5),
            due_date=date(2026, 3, 20),
            items=[InvoiceItemCreate(description="Sprint 2", quantity=Decimal("1"), unit_price=Decimal("2000"))],
        ),
    )

    assert [i.id for i in list_invoices(db_session, user_a.id, client_id=c1.id)] == [inv1.id]
    assert [i.id for i in list_invoices(db_session, user_a.id, status="paid")] == [inv1.id]
    assert [
        i.id
        for i in list_invoices(
            db_session,
            user_a.id,
            start_date=date(2026, 2, 1),
            end_date=date(2026, 4, 1),
        )
    ] == [inv2.id]
    assert [i.id for i in list_invoices(db_session, user_a.id, search="Omega")] == [inv2.id]

    delete_invoice(db_session, user_a.id, inv2.id)
    assert get_invoice(db_session, user_a.id, inv2.id) is None


def test_edit_invoice_preserves_payment_history_and_guards_currency(db_session, user_a):
    client = create_client(db_session, user_a.id, ClientCreate(name="Delta Ltd", email="ap@delta.in"))
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=15),
            currency="INR",
            items=[InvoiceItemCreate(description="Retainer", quantity=Decimal("1"), unit_price=Decimal("1000"))],
        ),
    )
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("1000.00"),
            payment_date=date.today(),
            payment_method=PaymentMethod.BANK_TRANSFER,
            reference="NEFT-101",
        ),
    )

    # Cannot shrink total below paid amount
    with pytest.raises(ValueError, match="less than amount already paid"):
        update_invoice(
            db_session,
            user_a.id,
            inv.id,
            InvoiceUpdate(
                client_id=client.id,
                issue_date=inv.issue_date,
                due_date=inv.due_date,
                currency="INR",
                items=[InvoiceItemCreate(description="Retainer", quantity=Decimal("1"), unit_price=Decimal("500"))],
            ),
        )

    # Cannot switch currency once paid
    with pytest.raises(ValueError, match="Cannot change invoice currency"):
        update_invoice(
            db_session,
            user_a.id,
            inv.id,
            InvoiceUpdate(
                client_id=client.id,
                issue_date=inv.issue_date,
                due_date=inv.due_date,
                currency="USD",
                items=[InvoiceItemCreate(description="Retainer", quantity=Decimal("1"), unit_price=Decimal("1000"))],
            ),
        )

    # Increasing total preserves existing payment and transitions status from paid -> partial
    edited = update_invoice(
        db_session,
        user_a.id,
        inv.id,
        InvoiceUpdate(
            client_id=client.id,
            issue_date=inv.issue_date,
            due_date=inv.due_date,
            currency="INR",
            items=[
                InvoiceItemCreate(description="Retainer", quantity=Decimal("1"), unit_price=Decimal("1000")),
                InvoiceItemCreate(description="Extra Scope", quantity=Decimal("1"), unit_price=Decimal("500")),
            ],
        ),
    )
    assert edited.total_amount == Decimal("1500.00")
    assert edited.amount_paid == Decimal("1000.00")
    assert edited.balance_due == Decimal("500.00")
    assert edited.status == "partial"
    assert len(edited.payments) == 1
    assert edited.payments[0].reference == "NEFT-101"


def test_invalid_dates_rejected():
    with pytest.raises(ValueError, match="Due date"):
        InvoiceCreate(
            client_id=1,
            issue_date=date(2026, 6, 15),
            due_date=date(2026, 6, 1),
            items=[InvoiceItemCreate(description="Test", quantity=Decimal("1"), unit_price=Decimal("100"))],
        )
