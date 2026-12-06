"""Invoice CRUD, financial calculation, and status lifecycle service."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional, Tuple

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from backend.models import Client, Invoice, InvoiceItem
from backend.schemas import InvoiceCreate, InvoiceItemCreate, InvoiceStatus, InvoiceUpdate

TWO_PLACES = Decimal("0.01")


def _money(val: Decimal) -> Decimal:
    return val.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def compute_invoice_totals(
    items: List[InvoiceItemCreate],
    tax_rate: Decimal,
    discount_amount: Decimal,
) -> Tuple[Decimal, Decimal, Decimal, Decimal, List[Tuple[InvoiceItemCreate, Decimal]]]:
    """Calculate subtotal, tax_amount, discount_amount, total_amount, and per-line totals."""
    line_pairs: List[Tuple[InvoiceItemCreate, Decimal]] = []
    subtotal = Decimal("0.00")
    for item in items:
        line_total = _money(item.quantity * item.unit_price)
        subtotal += line_total
        line_pairs.append((item, line_total))

    subtotal = _money(subtotal)
    discount = _money(discount_amount)
    if discount > subtotal:
        raise ValueError("Discount amount cannot exceed subtotal.")

    taxable_base = subtotal - discount
    tax_amount = _money(taxable_base * (tax_rate / Decimal("100")))
    total_amount = _money(taxable_base + tax_amount)
    return subtotal, tax_amount, discount, total_amount, line_pairs


def generate_invoice_number(db: Session, user_id: int, issue_date: Optional[date] = None) -> str:
    """Generate the next sequential invoice number for a user (e.g. INV-2026-0001)."""
    year = (issue_date or date.today()).year
    prefix = f"INV-{year}-"
    existing_numbers = list(
        db.scalars(
            select(Invoice.invoice_number).where(
                Invoice.user_id == user_id,
                Invoice.invoice_number.like(f"{prefix}%"),
            )
        ).all()
    )
    max_seq = 0
    for num in existing_numbers:
        suffix = num.removeprefix(prefix)
        if suffix.isdigit():
            max_seq = max(max_seq, int(suffix))
    return f"{prefix}{max_seq + 1:04d}"


def resolve_invoice_status(
    current_status: str,
    total_amount: Decimal,
    amount_paid: Decimal,
    due_date: date,
    as_of: Optional[date] = None,
) -> str:
    """Determine accurate status based on payment progress and due date."""
    today = as_of or date.today()
    if current_status == InvoiceStatus.CANCELLED.value:
        return InvoiceStatus.CANCELLED.value
    if current_status == InvoiceStatus.DRAFT.value and amount_paid <= Decimal("0.00"):
        return InvoiceStatus.DRAFT.value

    if total_amount > Decimal("0.00") and amount_paid >= total_amount:
        return InvoiceStatus.PAID.value
    if amount_paid > Decimal("0.00"):
        return InvoiceStatus.OVERDUE.value if due_date < today else InvoiceStatus.PARTIAL.value
    return InvoiceStatus.OVERDUE.value if due_date < today else InvoiceStatus.UNPAID.value


def refresh_overdue_statuses(
    db: Session, user_id: int, as_of: Optional[date] = None
) -> int:
    """Synchronize unpaid/partial invoices past due_date to overdue. Returns count updated."""
    today = as_of or date.today()
    candidates = list(
        db.scalars(
            select(Invoice).where(
                Invoice.user_id == user_id,
                Invoice.status.in_([InvoiceStatus.UNPAID.value, InvoiceStatus.PARTIAL.value]),
                Invoice.due_date < today,
            )
        ).all()
    )
    updated = 0
    for inv in candidates:
        if inv.amount_paid < inv.total_amount:
            inv.status = InvoiceStatus.OVERDUE.value
            updated += 1
    if updated:
        db.flush()
    return updated


def create_invoice(db: Session, user_id: int, payload: InvoiceCreate) -> Invoice:
    """Create a new invoice with validated line items and server-calculated totals."""
    client = db.scalar(
        select(Client).where(Client.id == payload.client_id, Client.user_id == user_id)
    )
    if client is None:
        raise ValueError("Selected client does not exist or access denied.")

    invoice_number = (
        payload.invoice_number.strip().upper()
        if payload.invoice_number and payload.invoice_number.strip()
        else generate_invoice_number(db, user_id, payload.issue_date)
    )

    duplicate = db.scalar(
        select(Invoice.id).where(
            Invoice.user_id == user_id, Invoice.invoice_number == invoice_number
        )
    )
    if duplicate is not None:
        raise ValueError(f"Invoice number '{invoice_number}' already exists.")

    subtotal, tax_amount, discount, total_amount, line_pairs = compute_invoice_totals(
        payload.items, payload.tax_rate, payload.discount_amount
    )

    initial_status = resolve_invoice_status(
        payload.status.value,
        total_amount=total_amount,
        amount_paid=Decimal("0.00"),
        due_date=payload.due_date,
    )

    invoice = Invoice(
        user_id=user_id,
        client_id=client.id,
        invoice_number=invoice_number,
        status=initial_status,
        issue_date=payload.issue_date,
        due_date=payload.due_date,
        currency=payload.currency.upper(),
        subtotal=subtotal,
        tax_rate=_money(payload.tax_rate),
        tax_amount=tax_amount,
        discount_amount=discount,
        total_amount=total_amount,
        amount_paid=Decimal("0.00"),
        notes=payload.notes.strip() if payload.notes else None,
        terms=payload.terms.strip() if payload.terms else None,
    )

    for item_data, line_total in line_pairs:
        invoice.items.append(
            InvoiceItem(
                description=item_data.description,
                quantity=_money(item_data.quantity),
                unit_price=_money(item_data.unit_price),
                line_total=line_total,
            )
        )

    db.add(invoice)
    db.flush()
    db.refresh(invoice)
    return invoice


def get_invoice(db: Session, user_id: int, invoice_id: int) -> Optional[Invoice]:
    """Fetch a single invoice with client, items, and payments."""
    return db.scalar(
        select(Invoice)
        .options(
            joinedload(Invoice.client),
            selectinload(Invoice.items),
            selectinload(Invoice.payments),
        )
        .where(Invoice.id == invoice_id, Invoice.user_id == user_id)
    )


def list_invoices(
    db: Session,
    user_id: int,
    status: Optional[str] = None,
    client_id: Optional[int] = None,
    search: Optional[str] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> List[Invoice]:
    """List invoices belonging to user_id with filters, auto-updating overdue statuses first."""
    refresh_overdue_statuses(db, user_id)

    stmt = (
        select(Invoice)
        .options(joinedload(Invoice.client), selectinload(Invoice.items))
        .where(Invoice.user_id == user_id)
    )

    if status and status != "all":
        stmt = stmt.where(Invoice.status == status)
    if client_id is not None:
        stmt = stmt.where(Invoice.client_id == client_id)
    if start_date is not None:
        stmt = stmt.where(Invoice.issue_date >= start_date)
    if end_date is not None:
        stmt = stmt.where(Invoice.issue_date <= end_date)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.join(Invoice.client).where(
            or_(
                Invoice.invoice_number.ilike(pattern),
                Client.name.ilike(pattern),
                Client.company.ilike(pattern),
            )
        )

    stmt = stmt.order_by(Invoice.issue_date.desc(), Invoice.id.desc())
    return list(db.scalars(stmt).all())


def update_invoice(
    db: Session, user_id: int, invoice_id: int, payload: InvoiceUpdate
) -> Invoice:
    """Update an invoice and its line items while strictly preserving payment history."""
    invoice = get_invoice(db, user_id, invoice_id)
    if invoice is None:
        raise ValueError("Invoice not found or access denied.")

    if invoice.status == InvoiceStatus.CANCELLED.value:
        raise ValueError("Cancelled invoices cannot be edited.")

    client = db.scalar(
        select(Client).where(Client.id == payload.client_id, Client.user_id == user_id)
    )
    if client is None:
        raise ValueError("Selected client does not exist or access denied.")

    # Compute authoritative paid amount from existing Payment records so history is never overwritten
    recorded_paid = _money(
        sum((p.amount for p in (invoice.payments or [])), Decimal("0.00"))
    )
    if recorded_paid > Decimal("0.00") and payload.currency.upper() != invoice.currency.upper():
        raise ValueError(
            "Cannot change invoice currency after payments have been recorded."
        )

    subtotal, tax_amount, discount, total_amount, line_pairs = compute_invoice_totals(
        payload.items, payload.tax_rate, payload.discount_amount
    )

    if total_amount < recorded_paid:
        raise ValueError(
            f"Updated total ({total_amount}) cannot be less than amount already paid ({recorded_paid})."
        )

    invoice.client_id = client.id
    invoice.issue_date = payload.issue_date
    invoice.due_date = payload.due_date
    invoice.currency = payload.currency.upper()
    invoice.subtotal = subtotal
    invoice.tax_rate = _money(payload.tax_rate)
    invoice.tax_amount = tax_amount
    invoice.discount_amount = discount
    invoice.total_amount = total_amount
    invoice.amount_paid = recorded_paid
    invoice.notes = payload.notes.strip() if payload.notes else None
    invoice.terms = payload.terms.strip() if payload.terms else None

    target_status = payload.status.value if payload.status else invoice.status
    invoice.status = resolve_invoice_status(
        target_status,
        total_amount=total_amount,
        amount_paid=recorded_paid,
        due_date=payload.due_date,
    )

    invoice.items.clear()
    db.flush()
    for item_data, line_total in line_pairs:
        invoice.items.append(
            InvoiceItem(
                description=item_data.description,
                quantity=_money(item_data.quantity),
                unit_price=_money(item_data.unit_price),
                line_total=line_total,
            )
        )

    db.flush()
    db.refresh(invoice)
    return invoice


def update_invoice_status(
    db: Session, user_id: int, invoice_id: int, new_status: InvoiceStatus
) -> Invoice:
    """Explicitly transition an invoice status (e.g. draft -> unpaid, or cancelled)."""
    invoice = get_invoice(db, user_id, invoice_id)
    if invoice is None:
        raise ValueError("Invoice not found or access denied.")

    if new_status == InvoiceStatus.CANCELLED and invoice.amount_paid > Decimal("0.00"):
        raise ValueError("Cannot cancel an invoice that already has recorded payments.")

    if new_status == InvoiceStatus.PAID and invoice.amount_paid < invoice.total_amount:
        raise ValueError(
            "To mark an invoice as paid, record the remaining payment in Payments."
        )

    if new_status == InvoiceStatus.CANCELLED:
        invoice.status = InvoiceStatus.CANCELLED.value
    elif new_status == InvoiceStatus.DRAFT and invoice.amount_paid == Decimal("0.00"):
        invoice.status = InvoiceStatus.DRAFT.value
    else:
        invoice.status = resolve_invoice_status(
            new_status.value,
            total_amount=invoice.total_amount,
            amount_paid=invoice.amount_paid,
            due_date=invoice.due_date,
        )

    db.flush()
    db.refresh(invoice)
    return invoice


def delete_invoice(
    db: Session,
    user_id: int,
    invoice_id: int,
    allow_cascade_payments: bool = False,
) -> None:
    """Delete an invoice. Refuses silently deleting payment history unless explicitly confirmed."""
    invoice = get_invoice(db, user_id, invoice_id)
    if invoice is None:
        raise ValueError("Invoice not found or access denied.")
    if invoice.payments and not allow_cascade_payments:
        raise ValueError(
            "Cannot delete an invoice with recorded payments without explicit confirmation."
        )
    db.delete(invoice)
    db.flush()
