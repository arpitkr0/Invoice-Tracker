"""Optional sample data seeder for testing/demo exploration (writes real records to SQLite)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.client_service import create_client
from backend.invoice_service import create_invoice
from backend.models import Client
from backend.payment_service import record_payment
from backend.schemas import (
    ClientCreate,
    InvoiceCreate,
    InvoiceItemCreate,
    InvoiceStatus,
    PaymentCreate,
    PaymentMethod,
)


def seed_sample_workspace_data(db: Session, user_id: int) -> dict:
    """Populate realistic sample clients, invoices, and payments into SQLite if workspace is empty."""
    existing = db.scalar(select(Client.id).where(Client.user_id == user_id).limit(1))
    if existing is not None:
        return {"seeded": False, "message": "Workspace already has client records."}

    today = date.today()

    c1 = create_client(
        db,
        user_id,
        ClientCreate(
            name="Aarav Mehta",
            company="Northstar FinTech Pvt Ltd",
            email="ap@northstarfintech.in",
            phone="+91 98201 44120",
            address="Bandra Kurla Complex, Mumbai, MH 400051",
            payment_terms_days=14,
            notes="Retainer + product design consulting",
        ),
    )
    c2 = create_client(
        db,
        user_id,
        ClientCreate(
            name="Sneha Kapoor",
            company="Apex Cloud Systems",
            email="finance@apexcloud.in",
            phone="+91 80 4120 9811",
            address="Indiranagar 100 Feet Rd, Bengaluru, KA 560038",
            payment_terms_days=30,
        ),
    )
    c3 = create_client(
        db,
        user_id,
        ClientCreate(
            name="Rohan Deshmukh",
            company="Lumina Health Labs",
            email="billing@luminahealth.org",
            phone="+91 20 6712 3300",
            address="Koregaon Park, Pune, MH 411001",
            payment_terms_days=15,
        ),
    )
    c4 = create_client(
        db,
        user_id,
        ClientCreate(
            name="Vikram Sethi",
            company="Vanguard Retail India",
            email="accounts@vanguardretail.in",
            phone="+91 11 4902 1180",
            address="CyberHub, Gurugram, HR 122002",
            payment_terms_days=14,
        ),
    )
    c5 = create_client(
        db,
        user_id,
        ClientCreate(
            name="Neha Iyer",
            company="Kaveri Logistics Tech",
            email="payables@kaverilogistics.com",
            phone="+91 44 2815 6620",
            address="T. Nagar, Chennai, TN 600017",
            payment_terms_days=15,
        ),
    )

    # Paid invoice (2 months ago)
    inv1 = create_invoice(
        db,
        user_id,
        InvoiceCreate(
            client_id=c1.id,
            issue_date=today - timedelta(days=68),
            due_date=today - timedelta(days=54),
            currency="INR",
            tax_rate=Decimal("18.0"),
            items=[
                InvoiceItemCreate(description="UX Architecture & Design System", quantity=Decimal("40"), unit_price=Decimal("2500")),
                InvoiceItemCreate(description="Interactive Prototype", quantity=Decimal("1"), unit_price=Decimal("35000")),
            ],
            notes="Thank you for partnering with us on Q3 launch.",
            terms="Net 14 days via NEFT/IMPS.",
        ),
    )
    record_payment(
        db,
        user_id,
        PaymentCreate(
            invoice_id=inv1.id,
            amount=inv1.total_amount,
            payment_date=today - timedelta(days=52),
            payment_method=PaymentMethod.BANK_TRANSFER,
            reference="NEFT-88412",
        ),
    )

    # Paid invoice (last month)
    inv2 = create_invoice(
        db,
        user_id,
        InvoiceCreate(
            client_id=c2.id,
            issue_date=today - timedelta(days=38),
            due_date=today - timedelta(days=8),
            currency="INR",
            tax_rate=Decimal("18.0"),
            items=[
                InvoiceItemCreate(description="Cloud Infrastructure Audit", quantity=Decimal("1"), unit_price=Decimal("85000")),
                InvoiceItemCreate(description="CI/CD Automation", quantity=Decimal("12"), unit_price=Decimal("3500")),
            ],
            terms="Net 30 days.",
        ),
    )
    record_payment(
        db,
        user_id,
        PaymentCreate(
            invoice_id=inv2.id,
            amount=inv2.total_amount,
            payment_date=today - timedelta(days=12),
            payment_method=PaymentMethod.UPI,
            reference="UPI-409182",
        ),
    )

    # Overdue invoice
    create_invoice(
        db,
        user_id,
        InvoiceCreate(
            client_id=c3.id,
            issue_date=today - timedelta(days=34),
            due_date=today - timedelta(days=19),
            currency="INR",
            tax_rate=Decimal("18.0"),
            items=[
                InvoiceItemCreate(description="Patient Portal Frontend Development", quantity=Decimal("30"), unit_price=Decimal("2200")),
                InvoiceItemCreate(description="Accessibility Remediation", quantity=Decimal("1"), unit_price=Decimal("18000")),
            ],
            notes="Phase 1 milestone delivery.",
            terms="Net 15 days.",
        ),
    )

    # Partially paid invoice (upcoming deadline)
    inv4 = create_invoice(
        db,
        user_id,
        InvoiceCreate(
            client_id=c4.id,
            issue_date=today - timedelta(days=10),
            due_date=today + timedelta(days=4),
            currency="INR",
            tax_rate=Decimal("18.0"),
            discount_amount=Decimal("5000.00"),
            items=[
                InvoiceItemCreate(description="E-commerce Analytics Dashboard", quantity=Decimal("1"), unit_price=Decimal("115000")),
            ],
            notes="50% deposit received; balance due upon final UAT sign-off.",
            terms="50% upfront, 50% on delivery.",
        ),
    )
    record_payment(
        db,
        user_id,
        PaymentCreate(
            invoice_id=inv4.id,
            amount=Decimal("64900.00"),
            payment_date=today - timedelta(days=8),
            payment_method=PaymentMethod.CREDIT_CARD,
            reference="RAZOR-99104",
        ),
    )

    # Unpaid invoice (upcoming deadline)
    create_invoice(
        db,
        user_id,
        InvoiceCreate(
            client_id=c1.id,
            issue_date=today - timedelta(days=3),
            due_date=today + timedelta(days=11),
            currency="INR",
            tax_rate=Decimal("18.0"),
            items=[
                InvoiceItemCreate(description="Monthly Advisory Retainer", quantity=Decimal("1"), unit_price=Decimal("65000")),
            ],
            terms="Net 14 days.",
        ),
    )

    # Unpaid invoice for 5th client
    create_invoice(
        db,
        user_id,
        InvoiceCreate(
            client_id=c5.id,
            issue_date=today - timedelta(days=2),
            due_date=today + timedelta(days=13),
            currency="INR",
            tax_rate=Decimal("18.0"),
            items=[
                InvoiceItemCreate(description="Fleet Tracking API Integration", quantity=Decimal("1"), unit_price=Decimal("55000")),
            ],
            terms="Net 15 days.",
        ),
    )

    # Draft invoice
    create_invoice(
        db,
        user_id,
        InvoiceCreate(
            client_id=c2.id,
            issue_date=today,
            due_date=today + timedelta(days=30),
            currency="INR",
            tax_rate=Decimal("18.0"),
            status=InvoiceStatus.DRAFT,
            items=[
                InvoiceItemCreate(description="Q1 Observability & Monitoring Setup", quantity=Decimal("1"), unit_price=Decimal("48000")),
            ],
            notes="Draft prepared for upcoming sprint kickoff.",
        ),
    )

    return {"seeded": True, "message": "Sample clients, invoices, and payments created in SQLite."}


def run_seed_cli() -> None:
    """Explicit CLI entry point to initialize DB and seed sample INR workspace data."""
    from backend.auth_service import get_or_create_default_user
    from backend.database import get_db, init_db

    init_db()
    with get_db() as db:
        user = get_or_create_default_user(db)
        result = seed_sample_workspace_data(db, user.id)
    print(result["message"])


if __name__ == "__main__":
    run_seed_cli()
