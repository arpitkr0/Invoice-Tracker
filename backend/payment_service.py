"""Payment recording and reconciliation service."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from backend.invoice_service import resolve_invoice_status
from backend.models import Invoice, Payment
from backend.schemas import InvoiceStatus, PaymentCreate

TWO_PLACES = Decimal("0.01")


def _money(val: Decimal) -> Decimal:
    return Decimal(val).quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _sync_invoice_payment_totals(db: Session, invoice: Invoice) -> None:
    """Authoritatively recompute invoice.amount_paid and status from persisted Payment rows."""
    db.flush()
    total_paid_raw = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.invoice_id == invoice.id
        )
    )
    total_paid = _money(Decimal(str(total_paid_raw or "0.00")))
    if total_paid < Decimal("0.00"):
        total_paid = Decimal("0.00")

    invoice.amount_paid = total_paid
    base_status = (
        InvoiceStatus.UNPAID.value
        if invoice.status == InvoiceStatus.DRAFT.value and total_paid > Decimal("0.00")
        else invoice.status
    )
    invoice.status = resolve_invoice_status(
        base_status,
        total_amount=invoice.total_amount,
        amount_paid=total_paid,
        due_date=invoice.due_date,
    )
    db.flush()


def record_payment(db: Session, user_id: int, payload: PaymentCreate) -> Payment:
    """Record a payment against an invoice inside a transaction and recalculate balance/status."""
    invoice = db.scalar(
        select(Invoice).where(Invoice.id == payload.invoice_id, Invoice.user_id == user_id)
    )
    if invoice is None:
        raise ValueError("Invoice not found or access denied.")

    if invoice.status == InvoiceStatus.CANCELLED.value:
        raise ValueError("Cannot record a payment for a cancelled invoice.")

    # Authoritative check against persisted payments
    existing_paid_raw = db.scalar(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.invoice_id == invoice.id
        )
    )
    existing_paid = _money(Decimal(str(existing_paid_raw or "0.00")))
    balance_due = _money(invoice.total_amount - existing_paid)
    if balance_due <= Decimal("0.00"):
        raise ValueError("This invoice is already paid in full.")

    amount = _money(payload.amount)
    if amount <= Decimal("0.00"):
        raise ValueError("Payment amount must be greater than zero.")
    if amount > balance_due:
        raise ValueError(
            f"Payment amount ({amount}) exceeds remaining balance due ({balance_due})."
        )

    payment = Payment(
        user_id=user_id,
        invoice_id=invoice.id,
        amount=amount,
        payment_date=payload.payment_date,
        payment_method=payload.payment_method.value,
        reference=payload.reference.strip() if payload.reference else None,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(payment)
    _sync_invoice_payment_totals(db, invoice)
    db.refresh(payment)
    return payment


def get_payment(db: Session, user_id: int, payment_id: int) -> Optional[Payment]:
    """Fetch a single payment scoped to user_id."""
    return db.scalar(
        select(Payment)
        .options(joinedload(Payment.invoice).joinedload(Invoice.client))
        .where(Payment.id == payment_id, Payment.user_id == user_id)
    )


def list_payments(
    db: Session,
    user_id: int,
    invoice_id: Optional[int] = None,
    client_id: Optional[int] = None,
) -> List[Payment]:
    """List payments belonging to user_id, joined with invoice and client."""
    stmt = (
        select(Payment)
        .options(joinedload(Payment.invoice).joinedload(Invoice.client))
        .where(Payment.user_id == user_id)
    )
    if invoice_id is not None:
        stmt = stmt.where(Payment.invoice_id == invoice_id)
    if client_id is not None:
        stmt = stmt.join(Payment.invoice).where(Invoice.client_id == client_id)

    stmt = stmt.order_by(Payment.payment_date.desc(), Payment.id.desc())
    return list(db.scalars(stmt).all())


def delete_payment(db: Session, user_id: int, payment_id: int) -> None:
    """Explicitly reverse/delete a recorded payment and recalculate the parent invoice status."""
    payment = db.scalar(
        select(Payment)
        .options(joinedload(Payment.invoice))
        .where(Payment.id == payment_id, Payment.user_id == user_id)
    )
    if payment is None:
        raise ValueError("Payment not found or access denied.")

    invoice = payment.invoice
    db.delete(payment)
    _sync_invoice_payment_totals(db, invoice)
