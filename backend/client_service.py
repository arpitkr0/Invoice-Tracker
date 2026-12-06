"""Client management and billing history service."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from backend.models import Client, Invoice, Payment
from backend.schemas import ClientCreate, ClientUpdate


def create_client(db: Session, user_id: int, payload: ClientCreate) -> Client:
    """Create a new client scoped to user_id."""
    client = Client(
        user_id=user_id,
        name=payload.name,
        company=payload.company.strip() if payload.company else None,
        email=payload.email,
        phone=payload.phone.strip() if payload.phone else None,
        address=payload.address.strip() if payload.address else None,
        tax_id=payload.tax_id.strip() if payload.tax_id else None,
        payment_terms_days=payload.payment_terms_days,
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(client)
    db.flush()
    db.refresh(client)
    return client


def get_client(db: Session, user_id: int, client_id: int) -> Optional[Client]:
    """Retrieve a single client belonging to user_id."""
    return db.scalar(
        select(Client).where(Client.id == client_id, Client.user_id == user_id)
    )


def list_clients(db: Session, user_id: int, search: Optional[str] = None) -> List[Client]:
    """List clients belonging to user_id with optional text search."""
    stmt = select(Client).where(Client.user_id == user_id)
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Client.name.ilike(pattern),
                Client.company.ilike(pattern),
                Client.email.ilike(pattern),
            )
        )
    stmt = stmt.order_by(Client.name.asc())
    return list(db.scalars(stmt).all())


def update_client(db: Session, user_id: int, client_id: int, payload: ClientUpdate) -> Client:
    """Update an existing client owned by user_id."""
    client = get_client(db, user_id, client_id)
    if client is None:
        raise ValueError("Client not found or access denied.")

    client.name = payload.name
    client.company = payload.company.strip() if payload.company else None
    client.email = payload.email
    client.phone = payload.phone.strip() if payload.phone else None
    client.address = payload.address.strip() if payload.address else None
    client.tax_id = payload.tax_id.strip() if payload.tax_id else None
    client.payment_terms_days = payload.payment_terms_days
    client.notes = payload.notes.strip() if payload.notes else None
    db.flush()
    db.refresh(client)
    return client


def delete_client(db: Session, user_id: int, client_id: int) -> None:
    """Delete a client if they have no associated invoices."""
    client = get_client(db, user_id, client_id)
    if client is None:
        raise ValueError("Client not found or access denied.")

    existing_invoice = db.scalar(
        select(Invoice.id).where(Invoice.user_id == user_id, Invoice.client_id == client_id).limit(1)
    )
    if existing_invoice is not None:
        raise ValueError(
            "Cannot delete client with existing invoices. Delete or reassign their invoices first."
        )

    db.delete(client)
    db.flush()


def get_client_billing_summary(db: Session, user_id: int, client_id: int) -> Dict[str, Any]:
    """Compute real billing metrics and invoice history for a specific client."""
    client = get_client(db, user_id, client_id)
    if client is None:
        raise ValueError("Client not found or access denied.")

    invoices = list(
        db.scalars(
            select(Invoice)
            .options(joinedload(Invoice.client))
            .where(Invoice.user_id == user_id, Invoice.client_id == client_id)
            .order_by(Invoice.issue_date.desc(), Invoice.id.desc())
        ).all()
    )

    payments = list(
        db.scalars(
            select(Payment)
            .join(Payment.invoice)
            .options(joinedload(Payment.invoice).joinedload(Invoice.client))
            .where(Payment.user_id == user_id, Invoice.client_id == client_id)
            .order_by(Payment.payment_date.desc(), Payment.id.desc())
        ).all()
    )

    active_invoices = [inv for inv in invoices if inv.status != "cancelled"]
    total_billed = sum((inv.total_amount for inv in active_invoices), Decimal("0.00"))
    total_paid = sum((inv.amount_paid for inv in active_invoices), Decimal("0.00"))
    outstanding = sum((inv.balance_due for inv in active_invoices), Decimal("0.00"))
    overdue_count = sum(1 for inv in active_invoices if inv.status == "overdue")

    return {
        "client": client,
        "invoice_count": len(invoices),
        "overdue_count": overdue_count,
        "total_billed": float(total_billed),
        "total_paid": float(total_paid),
        "outstanding_balance": float(outstanding),
        "invoices": invoices,
        "payments": payments,
    }


def list_clients_with_stats(
    db: Session, user_id: int, search: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Return clients enriched with aggregated invoice totals."""
    stmt = (
        select(Client)
        .options(selectinload(Client.invoices))
        .where(Client.user_id == user_id)
    )
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        stmt = stmt.where(
            or_(
                Client.name.ilike(pattern),
                Client.company.ilike(pattern),
                Client.email.ilike(pattern),
            )
        )
    clients = list(db.scalars(stmt.order_by(Client.name.asc())).all())

    results: List[Dict[str, Any]] = []
    for client in clients:
        active = [inv for inv in client.invoices if inv.status != "cancelled"]
        billed = sum((inv.total_amount for inv in active), Decimal("0.00"))
        paid = sum((inv.amount_paid for inv in active), Decimal("0.00"))
        outstanding = sum((inv.balance_due for inv in active), Decimal("0.00"))
        results.append(
            {
                "id": client.id,
                "name": client.name,
                "company": client.company or "-",
                "email": client.email,
                "phone": client.phone or "-",
                "payment_terms_days": client.payment_terms_days,
                "invoice_count": len(client.invoices),
                "total_billed": float(billed),
                "total_paid": float(paid),
                "outstanding_balance": float(outstanding),
            }
        )
    return results
