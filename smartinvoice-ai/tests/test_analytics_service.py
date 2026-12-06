"""Tests for analytics_service real SQLite aggregations."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from backend.analytics_service import (
    build_financial_context_snapshot,
    get_aging_buckets,
    get_dashboard_kpis,
    get_monthly_invoice_generation_series,
    get_monthly_revenue_series,
    get_overdue_statistics,
    get_paid_vs_unpaid_summary,
    get_quarterly_revenue_series,
    get_recent_activity,
    get_top_clients,
)
from backend.client_service import create_client
from backend.invoice_service import create_invoice
from backend.payment_service import record_payment
from backend.schemas import (
    ClientCreate,
    InvoiceCreate,
    InvoiceItemCreate,
    InvoiceStatus,
    PaymentCreate,
)


def test_analytics_reflects_real_records_only(db_session, user_a, user_b):
    # Empty state returns zeros
    empty_kpis = get_dashboard_kpis(db_session, user_a.id)
    assert empty_kpis["total_billed"] == 0.0
    assert empty_kpis["total_revenue"] == 0.0

    c1 = create_client(db_session, user_a.id, ClientCreate(name="Client One", email="c1@test.com"))
    c2 = create_client(db_session, user_a.id, ClientCreate(name="Client Two", email="c2@test.com"))

    today = date.today()
    # Paid invoice 1000
    inv1 = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=c1.id,
            issue_date=today - timedelta(days=10),
            due_date=today + timedelta(days=5),
            items=[InvoiceItemCreate(description="Dev", quantity=Decimal("1"), unit_price=Decimal("1000"))],
        ),
    )
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(invoice_id=inv1.id, amount=Decimal("1000"), payment_date=today - timedelta(days=5)),
    )

    # Overdue invoice 500
    create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=c2.id,
            issue_date=today - timedelta(days=30),
            due_date=today - timedelta(days=10),
            items=[InvoiceItemCreate(description="Audit", quantity=Decimal("1"), unit_price=Decimal("500"))],
        ),
    )

    # Draft invoice 9999 (excluded from billed/revenue KPIs)
    create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=c1.id,
            issue_date=today,
            due_date=today + timedelta(days=14),
            status=InvoiceStatus.DRAFT,
            items=[InvoiceItemCreate(description="Draft", quantity=Decimal("1"), unit_price=Decimal("9999"))],
        ),
    )

    kpis = get_dashboard_kpis(db_session, user_a.id)
    assert kpis["total_billed"] == 1500.0
    assert kpis["total_revenue"] == 1000.0
    assert kpis["pending_amount"] == 500.0
    assert kpis["overdue_amount"] == 500.0
    assert kpis["paid_count"] == 1
    assert kpis["overdue_count"] == 1
    assert kpis["draft_count"] == 1

    # User B remains completely isolated
    assert get_dashboard_kpis(db_session, user_b.id)["total_billed"] == 0.0

    top = get_top_clients(db_session, user_a.id)
    assert top[0]["client_name"] == "Client One"

    aging = {b["bucket"]: b["amount"] for b in get_aging_buckets(db_session, user_a.id, as_of=today)}
    assert aging["1-30 Days Overdue"] == 500.0

    series = get_monthly_revenue_series(db_session, user_a.id)
    assert len(series) >= 1

    gen_series = get_monthly_invoice_generation_series(db_session, user_a.id)
    assert sum(row["invoice_count"] for row in gen_series) == 3

    paid_vs_unpaid = {row["category"]: row["amount"] for row in get_paid_vs_unpaid_summary(db_session, user_a.id)}
    assert paid_vs_unpaid["Paid"] == 1000.0
    assert paid_vs_unpaid["Unpaid (Open & Overdue)"] == 500.0

    activity = get_recent_activity(db_session, user_a.id, limit=5, as_of=today)
    assert len(activity["recent_invoices"]) == 3
    assert len(activity["recent_payments"]) == 1
    assert len(activity["upcoming_deadlines"]) == 1

    snapshot = build_financial_context_snapshot(db_session, user_a.id)
    assert len(snapshot["overdue_invoices"]) == 1


def test_quarterly_trends_overdue_stats_and_date_filters(db_session, user_a):
    c1 = create_client(db_session, user_a.id, ClientCreate(name="Q Client", email="q@test.in"))

    # Q1 invoice (paid)
    inv_q1 = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=c1.id,
            issue_date=date(2026, 2, 10),
            due_date=date(2026, 2, 24),
            items=[InvoiceItemCreate(description="Q1 Work", quantity=Decimal("1"), unit_price=Decimal("2000"))],
        ),
    )
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(invoice_id=inv_q1.id, amount=Decimal("2000"), payment_date=date(2026, 2, 15)),
    )

    # Q2 invoice (overdue)
    create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=c1.id,
            issue_date=date(2026, 5, 5),
            due_date=date(2026, 5, 20),
            items=[InvoiceItemCreate(description="Q2 Work", quantity=Decimal("1"), unit_price=Decimal("3000"))],
        ),
    )

    quarterly = get_quarterly_revenue_series(db_session, user_a.id)
    q_map = {row["quarter"]: row for row in quarterly}
    assert q_map["2026-Q1"]["billed"] == 2000.0
    assert q_map["2026-Q1"]["collected"] == 2000.0
    assert q_map["2026-Q2"]["billed"] == 3000.0
    assert q_map["2026-Q2"]["collected"] == 0.0

    # Date filter scoped to Q1 only
    q1_kpis = get_dashboard_kpis(
        db_session, user_a.id, start_date=date(2026, 1, 1), end_date=date(2026, 3, 31)
    )
    assert q1_kpis["total_billed"] == 2000.0
    assert q1_kpis["total_revenue"] == 2000.0
    assert q1_kpis["overdue_count"] == 0

    overdue_stats = get_overdue_statistics(db_session, user_a.id, as_of=date(2026, 5, 30))
    assert overdue_stats["overdue_count"] == 1
    assert overdue_stats["overdue_amount"] == 3000.0
    assert overdue_stats["overdue_rate_pct"] == 50.0
    assert overdue_stats["avg_days_overdue"] == 10.0
    assert overdue_stats["max_days_overdue"] == 10
