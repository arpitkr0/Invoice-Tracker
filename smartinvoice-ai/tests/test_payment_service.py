"""Tests for payment_service covering partial payments, overdue status, guards, and transactions."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import pytest

from backend.client_service import create_client
from backend.database import configure_engine, get_db, init_db
from backend.invoice_service import create_invoice, delete_invoice, get_invoice, update_invoice_status
from backend.payment_service import delete_payment, list_payments, record_payment
from backend.schemas import (
    ClientCreate,
    InvoiceCreate,
    InvoiceItemCreate,
    InvoiceStatus,
    PaymentCreate,
    PaymentMethod,
)
from utils.formatters import humanize_payment_method


def test_multiple_partial_payments_and_all_methods(db_session, user_a):
    client = create_client(
        db_session, user_a.id, ClientCreate(name="Gamma LLC", email="pay@gamma.in")
    )
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=15),
            items=[InvoiceItemCreate(description="Sprint", quantity=Decimal("1"), unit_price=Decimal("1000"))],
        ),
    )
    assert inv.status == "unpaid"

    # Installment 1: Cash
    p1 = record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("250.00"),
            payment_date=date.today(),
            payment_method=PaymentMethod.CASH,
            reference="CASH-01",
            notes="Initial advance",
        ),
    )
    # Installment 2: UPI
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("250.00"),
            payment_date=date.today(),
            payment_method=PaymentMethod.UPI,
            reference="UPI-02",
        ),
    )
    # Installment 3: Card
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("200.00"),
            payment_date=date.today(),
            payment_method=PaymentMethod.CARD,
            reference="CARD-03",
        ),
    )

    mid = get_invoice(db_session, user_a.id, inv.id)
    assert mid.status == "partial"
    assert mid.amount_paid == Decimal("700.00")
    assert mid.balance_due == Decimal("300.00")

    # Overpayment above remaining 300 must fail
    with pytest.raises(ValueError, match="exceeds remaining balance"):
        record_payment(
            db_session,
            user_a.id,
            PaymentCreate(
                invoice_id=inv.id,
                amount=Decimal("300.01"),
                payment_date=date.today(),
                payment_method=PaymentMethod.BANK_TRANSFER,
            ),
        )

    # Final Installment 4: Other -> transitions to paid
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("300.00"),
            payment_date=date.today(),
            payment_method=PaymentMethod.OTHER,
        ),
    )
    paid_inv = get_invoice(db_session, user_a.id, inv.id)
    assert paid_inv.status == "paid"
    assert paid_inv.amount_paid == Decimal("1000.00")
    assert paid_inv.balance_due == Decimal("0.00")
    assert len(list_payments(db_session, user_a.id, invoice_id=inv.id)) == 4

    # Cannot pay an already paid invoice
    with pytest.raises(ValueError, match="already paid in full"):
        record_payment(
            db_session,
            user_a.id,
            PaymentCreate(
                invoice_id=inv.id,
                amount=Decimal("10.00"),
                payment_date=date.today(),
                payment_method=PaymentMethod.CASH,
            ),
        )

    # Silent invoice deletion with payments is blocked unless explicitly allowed
    with pytest.raises(ValueError, match="without explicit confirmation"):
        delete_invoice(db_session, user_a.id, inv.id)

    # Reversing first payment updates balance and returns to partial
    delete_payment(db_session, user_a.id, p1.id)
    reverted = get_invoice(db_session, user_a.id, inv.id)
    assert reverted.status == "partial"
    assert reverted.amount_paid == Decimal("750.00")
    assert reverted.balance_due == Decimal("250.00")

    assert humanize_payment_method("cash") == "Cash"
    assert humanize_payment_method("upi") == "UPI"
    assert humanize_payment_method("bank_transfer") == "Bank Transfer"
    assert humanize_payment_method("card") == "Card"
    assert humanize_payment_method("other") == "Other"


def test_overdue_invoice_partial_and_full_payment_transitions(db_session, user_a):
    client = create_client(db_session, user_a.id, ClientCreate(name="Overdue Co", email="ap@over.in"))
    past_due = date.today() - timedelta(days=10)
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=past_due - timedelta(days=14),
            due_date=past_due,
            items=[InvoiceItemCreate(description="Dev", quantity=Decimal("1"), unit_price=Decimal("800"))],
        ),
    )
    assert inv.status == "overdue"

    # Partial payment on an overdue invoice leaves it overdue while balance remains past due
    p_part = record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("300.00"),
            payment_date=date.today(),
            payment_method=PaymentMethod.BANK_TRANSFER,
        ),
    )
    mid = get_invoice(db_session, user_a.id, inv.id)
    assert mid.status == "overdue"
    assert mid.balance_due == Decimal("500.00")

    # Paying remaining balance transitions overdue -> paid
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("500.00"),
            payment_date=date.today(),
            payment_method=PaymentMethod.UPI,
        ),
    )
    done = get_invoice(db_session, user_a.id, inv.id)
    assert done.status == "paid"
    assert done.balance_due == Decimal("0.00")

    # Reversing partial payment returns overdue invoice to overdue
    delete_payment(db_session, user_a.id, p_part.id)
    after_rev = get_invoice(db_session, user_a.id, inv.id)
    assert after_rev.status == "overdue"
    assert after_rev.balance_due == Decimal("300.00")


def test_cancelled_invoice_cannot_receive_payment(db_session, user_a):
    client = create_client(db_session, user_a.id, ClientCreate(name="Cancel Co", email="c@cancel.in"))
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=7),
            items=[InvoiceItemCreate(description="Work", quantity=Decimal("1"), unit_price=Decimal("400"))],
        ),
    )
    update_invoice_status(db_session, user_a.id, inv.id, InvoiceStatus.CANCELLED)

    with pytest.raises(ValueError, match="cancelled invoice"):
        record_payment(
            db_session,
            user_a.id,
            PaymentCreate(
                invoice_id=inv.id,
                amount=Decimal("100.00"),
                payment_date=date.today(),
                payment_method=PaymentMethod.CASH,
            ),
        )


def test_transaction_rollback_prevents_partial_state_on_error(tmp_path):
    from backend.auth_service import get_or_create_default_user

    db_url = f"sqlite:///{(tmp_path / 'tx_rollback.db').as_posix()}"
    eng = configure_engine(db_url)
    init_db(eng)

    with get_db() as db:
        user = get_or_create_default_user(db)
        client = create_client(db, user.id, ClientCreate(name="TX Client", email="tx@test.in"))
        inv = create_invoice(
            db,
            user.id,
            InvoiceCreate(
                client_id=client.id,
                issue_date=date.today(),
                due_date=date.today() + timedelta(days=10),
                items=[InvoiceItemCreate(description="Service", quantity=Decimal("1"), unit_price=Decimal("500"))],
            ),
        )
        inv_id = inv.id
        user_id = user.id

    # Attempt valid payment followed by invalid overpayment inside one transaction -> entire TX rolls back
    with pytest.raises(ValueError, match="exceeds remaining balance"):
        with get_db() as db:
            record_payment(
                db,
                user_id,
                PaymentCreate(
                    invoice_id=inv_id,
                    amount=Decimal("200.00"),
                    payment_date=date.today(),
                    payment_method=PaymentMethod.UPI,
                ),
            )
            record_payment(
                db,
                user_id,
                PaymentCreate(
                    invoice_id=inv_id,
                    amount=Decimal("400.00"),
                    payment_date=date.today(),
                    payment_method=PaymentMethod.UPI,
                ),
            )

    with get_db() as db:
        check_inv = get_invoice(db, user_id, inv_id)
        assert check_inv.amount_paid == Decimal("0.00")
        assert check_inv.status == "unpaid"
        assert len(list_payments(db, user_id, invoice_id=inv_id)) == 0

    eng.dispose()
