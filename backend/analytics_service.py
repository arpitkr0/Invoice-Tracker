"""Financial analytics engine computing real-time metrics from SQLite."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from backend.invoice_service import refresh_overdue_statuses
from backend.models import Client, Invoice, Payment
from backend.schemas import InvoiceStatus


def _to_float(val: Decimal | float | int | None) -> float:
    return round(float(val or 0), 2)


def _apply_invoice_date_filter(stmt, start_date: date | None, end_date: date | None):
    if start_date is not None:
        stmt = stmt.where(Invoice.issue_date >= start_date)
    if end_date is not None:
        stmt = stmt.where(Invoice.issue_date <= end_date)
    return stmt


def _apply_payment_date_filter(stmt, start_date: date | None, end_date: date | None):
    if start_date is not None:
        stmt = stmt.where(Payment.payment_date >= start_date)
    if end_date is not None:
        stmt = stmt.where(Payment.payment_date <= end_date)
    return stmt


def get_dashboard_kpis(
    db: Session,
    user_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> Dict[str, Any]:
    """Compute core KPI metrics directly from database records for user_id."""
    refresh_overdue_statuses(db, user_id)

    inv_stmt = _apply_invoice_date_filter(
        select(Invoice).where(Invoice.user_id == user_id),
        start_date,
        end_date,
    )
    invoices = list(db.scalars(inv_stmt).all())
    client_count = db.scalar(
        select(func.count(Client.id)).where(Client.user_id == user_id)
    ) or 0

    active = [inv for inv in invoices if inv.status != InvoiceStatus.CANCELLED.value]
    non_draft = [inv for inv in active if inv.status != InvoiceStatus.DRAFT.value]

    total_billed = sum((inv.total_amount for inv in non_draft), Decimal("0.00"))
    # When filtering by date range, also compute collected from Payments in that period vs invoice.amount_paid
    if start_date is not None or end_date is not None:
        pay_stmt = _apply_payment_date_filter(
            select(Payment).where(Payment.user_id == user_id),
            start_date,
            end_date,
        )
        period_payments = list(db.scalars(pay_stmt).all())
        total_collected = sum((p.amount for p in period_payments), Decimal("0.00"))
    else:
        total_collected = sum((inv.amount_paid for inv in non_draft), Decimal("0.00"))

    overdue_amount = sum(
        (inv.balance_due for inv in non_draft if inv.status == InvoiceStatus.OVERDUE.value),
        Decimal("0.00"),
    )
    pending_amount = sum(
        (
            inv.balance_due
            for inv in non_draft
            if inv.status in {
                InvoiceStatus.UNPAID.value,
                InvoiceStatus.PARTIAL.value,
                InvoiceStatus.OVERDUE.value,
            }
        ),
        Decimal("0.00"),
    )

    collection_rate = (
        round((float(total_collected) / float(total_billed)) * 100.0, 1)
        if total_billed > Decimal("0.00")
        else 0.0
    )
    avg_invoice = (
        round(float(total_billed) / len(non_draft), 2) if non_draft else 0.0
    )

    counts = defaultdict(int)
    for inv in invoices:
        counts[inv.status] += 1

    return {
        "total_billed": _to_float(total_billed),
        "total_revenue": _to_float(total_collected),
        "pending_amount": _to_float(pending_amount),
        "overdue_amount": _to_float(overdue_amount),
        "collection_rate_pct": collection_rate,
        "avg_invoice_value": avg_invoice,
        "total_invoices": len(invoices),
        "active_invoices": len(non_draft),
        "paid_count": counts[InvoiceStatus.PAID.value],
        "unpaid_count": counts[InvoiceStatus.UNPAID.value],
        "partial_count": counts[InvoiceStatus.PARTIAL.value],
        "overdue_count": counts[InvoiceStatus.OVERDUE.value],
        "draft_count": counts[InvoiceStatus.DRAFT.value],
        "cancelled_count": counts[InvoiceStatus.CANCELLED.value],
        "client_count": int(client_count),
    }


def get_monthly_revenue_series(
    db: Session,
    user_id: int,
    months: int = 12,
    start_date: date | None = None,
    end_date: date | None = None,
) -> List[Dict[str, Any]]:
    """Aggregate monthly billed vs collected amounts from real invoices and payments."""
    inv_stmt = _apply_invoice_date_filter(
        select(Invoice).where(
            Invoice.user_id == user_id,
            Invoice.status.notin_([InvoiceStatus.CANCELLED.value, InvoiceStatus.DRAFT.value]),
        ),
        start_date,
        end_date,
    )
    pay_stmt = _apply_payment_date_filter(
        select(Payment).where(Payment.user_id == user_id),
        start_date,
        end_date,
    )
    invoices = list(db.scalars(inv_stmt).all())
    payments = list(db.scalars(pay_stmt).all())

    billed_by_month: Dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    collected_by_month: Dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    count_by_month: Dict[str, int] = defaultdict(int)

    for inv in invoices:
        key = inv.issue_date.strftime("%Y-%m")
        billed_by_month[key] += inv.total_amount
        count_by_month[key] += 1

    for pay in payments:
        key = pay.payment_date.strftime("%Y-%m")
        collected_by_month[key] += pay.amount

    all_keys = sorted(set(billed_by_month.keys()) | set(collected_by_month.keys()))
    if months > 0 and len(all_keys) > months:
        all_keys = all_keys[-months:]

    return [
        {
            "month": key,
            "billed": _to_float(billed_by_month[key]),
            "collected": _to_float(collected_by_month[key]),
            "invoice_count": count_by_month[key],
        }
        for key in all_keys
    ]


def get_quarterly_revenue_series(
    db: Session,
    user_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> List[Dict[str, Any]]:
    """Aggregate quarterly billed vs collected amounts from real invoices and payments."""
    inv_stmt = _apply_invoice_date_filter(
        select(Invoice).where(
            Invoice.user_id == user_id,
            Invoice.status.notin_([InvoiceStatus.CANCELLED.value, InvoiceStatus.DRAFT.value]),
        ),
        start_date,
        end_date,
    )
    pay_stmt = _apply_payment_date_filter(
        select(Payment).where(Payment.user_id == user_id),
        start_date,
        end_date,
    )
    invoices = list(db.scalars(inv_stmt).all())
    payments = list(db.scalars(pay_stmt).all())

    billed_by_q: Dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    collected_by_q: Dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    count_by_q: Dict[str, int] = defaultdict(int)

    def _q_key(d: date) -> str:
        quarter = ((d.month - 1) // 3) + 1
        return f"{d.year}-Q{quarter}"

    for inv in invoices:
        key = _q_key(inv.issue_date)
        billed_by_q[key] += inv.total_amount
        count_by_q[key] += 1

    for pay in payments:
        key = _q_key(pay.payment_date)
        collected_by_q[key] += pay.amount

    all_keys = sorted(set(billed_by_q.keys()) | set(collected_by_q.keys()))
    return [
        {
            "quarter": key,
            "billed": _to_float(billed_by_q[key]),
            "collected": _to_float(collected_by_q[key]),
            "invoice_count": count_by_q[key],
        }
        for key in all_keys
    ]


def get_overdue_statistics(
    db: Session,
    user_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
    as_of: date | None = None,
) -> Dict[str, Any]:
    """Compute detailed overdue statistics (count, total balance, overdue rate, avg/max days overdue)."""
    today = as_of or date.today()
    refresh_overdue_statuses(db, user_id, as_of=today)

    inv_stmt = _apply_invoice_date_filter(
        select(Invoice).where(
            Invoice.user_id == user_id,
            Invoice.status.notin_([InvoiceStatus.CANCELLED.value, InvoiceStatus.DRAFT.value]),
        ),
        start_date,
        end_date,
    )
    active = list(db.scalars(inv_stmt).all())
    overdue = [inv for inv in active if inv.status == InvoiceStatus.OVERDUE.value]

    overdue_amount = sum((inv.balance_due for inv in overdue), Decimal("0.00"))
    days_list = [max(0, (today - inv.due_date).days) for inv in overdue]

    overdue_rate_pct = (
        round((len(overdue) / len(active)) * 100.0, 1) if active else 0.0
    )
    avg_days = round(sum(days_list) / len(days_list), 1) if days_list else 0.0
    max_days = max(days_list) if days_list else 0

    return {
        "overdue_count": len(overdue),
        "active_invoice_count": len(active),
        "overdue_amount": _to_float(overdue_amount),
        "overdue_rate_pct": overdue_rate_pct,
        "avg_days_overdue": avg_days,
        "max_days_overdue": max_days,
    }


def get_monthly_invoice_generation_series(
    db: Session, user_id: int, months: int = 12
) -> List[Dict[str, Any]]:
    """Aggregate monthly invoice counts and billed totals from real Invoice records."""
    invoices = list(
        db.scalars(
            select(Invoice).where(
                Invoice.user_id == user_id,
                Invoice.status != InvoiceStatus.CANCELLED.value,
            )
        ).all()
    )

    counts: Dict[str, int] = defaultdict(int)
    totals: Dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))
    for inv in invoices:
        key = inv.issue_date.strftime("%Y-%m")
        counts[key] += 1
        totals[key] += inv.total_amount

    keys = sorted(counts.keys())
    if months > 0 and len(keys) > months:
        keys = keys[-months:]

    return [
        {
            "month": key,
            "invoice_count": counts[key],
            "billed_amount": _to_float(totals[key]),
        }
        for key in keys
    ]


def get_paid_vs_unpaid_summary(db: Session, user_id: int) -> List[Dict[str, Any]]:
    """Return Paid vs Unpaid monetary breakdown across active non-draft invoices."""
    refresh_overdue_statuses(db, user_id)
    kpis = get_dashboard_kpis(db, user_id)
    paid = kpis["total_revenue"]
    unpaid = kpis["pending_amount"]
    rows = []
    if paid > 0:
        rows.append({"category": "Paid", "amount": paid})
    if unpaid > 0:
        rows.append({"category": "Unpaid (Open & Overdue)", "amount": unpaid})
    return rows


def get_recent_activity(
    db: Session, user_id: int, limit: int = 5, as_of: date | None = None
) -> Dict[str, List[Any]]:
    """Fetch recently created invoices, recent payments, and upcoming deadlines."""
    today = as_of or date.today()
    refresh_overdue_statuses(db, user_id, as_of=today)

    recent_invoices = list(
        db.scalars(
            select(Invoice)
            .options(joinedload(Invoice.client))
            .where(Invoice.user_id == user_id)
            .order_by(Invoice.created_at.desc(), Invoice.id.desc())
            .limit(limit)
        ).all()
    )

    recent_payments = list(
        db.scalars(
            select(Payment)
            .options(joinedload(Payment.invoice).joinedload(Invoice.client))
            .where(Payment.user_id == user_id)
            .order_by(Payment.payment_date.desc(), Payment.id.desc())
            .limit(limit)
        ).all()
    )

    upcoming_deadlines = list(
        db.scalars(
            select(Invoice)
            .options(joinedload(Invoice.client))
            .where(
                Invoice.user_id == user_id,
                Invoice.status.in_(
                    [
                        InvoiceStatus.UNPAID.value,
                        InvoiceStatus.PARTIAL.value,
                        InvoiceStatus.OVERDUE.value,
                    ]
                ),
            )
            .order_by(Invoice.due_date.asc(), Invoice.id.asc())
            .limit(limit)
        ).all()
    )

    return {
        "recent_invoices": recent_invoices,
        "recent_payments": recent_payments,
        "upcoming_deadlines": upcoming_deadlines,
    }


def get_status_breakdown(
    db: Session,
    user_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> List[Dict[str, Any]]:
    """Return invoice count and monetary total grouped by status."""
    refresh_overdue_statuses(db, user_id)
    stmt = _apply_invoice_date_filter(
        select(Invoice).where(Invoice.user_id == user_id),
        start_date,
        end_date,
    )
    invoices = list(db.scalars(stmt).all())
    grouped: Dict[str, Dict[str, Any]] = {}
    for inv in invoices:
        entry = grouped.setdefault(
            inv.status,
            {"status": inv.status, "count": 0, "total_amount": Decimal("0.00"), "balance_due": Decimal("0.00")},
        )
        entry["count"] += 1
        entry["total_amount"] += inv.total_amount
        entry["balance_due"] += inv.balance_due

    order = ["paid", "partial", "unpaid", "overdue", "draft", "cancelled"]
    rows = []
    for status in order:
        if status in grouped:
            item = grouped[status]
            rows.append(
                {
                    "status": status,
                    "count": item["count"],
                    "total_amount": _to_float(item["total_amount"]),
                    "balance_due": _to_float(item["balance_due"]),
                }
            )
    return rows


def get_top_clients(
    db: Session,
    user_id: int,
    limit: int = 5,
    start_date: date | None = None,
    end_date: date | None = None,
) -> List[Dict[str, Any]]:
    """Return top clients ranked by total billed amount."""
    stmt = _apply_invoice_date_filter(
        select(Invoice)
        .options(joinedload(Invoice.client))
        .where(
            Invoice.user_id == user_id,
            Invoice.status.notin_([InvoiceStatus.CANCELLED.value, InvoiceStatus.DRAFT.value]),
        ),
        start_date,
        end_date,
    )
    invoices = list(db.scalars(stmt).all())

    by_client: Dict[int, Dict[str, Any]] = {}
    for inv in invoices:
        cid = inv.client_id
        if cid not in by_client:
            by_client[cid] = {
                "client_id": cid,
                "client_name": inv.client.name if inv.client else f"Client #{cid}",
                "company": inv.client.company if inv.client and inv.client.company else "-",
                "invoice_count": 0,
                "total_billed": Decimal("0.00"),
                "total_paid": Decimal("0.00"),
                "outstanding": Decimal("0.00"),
            }
        entry = by_client[cid]
        entry["invoice_count"] += 1
        entry["total_billed"] += inv.total_amount
        entry["total_paid"] += inv.amount_paid
        entry["outstanding"] += inv.balance_due

    sorted_clients = sorted(
        by_client.values(), key=lambda x: x["total_billed"], reverse=True
    )[:limit]

    return [
        {
            "client_id": c["client_id"],
            "client_name": c["client_name"],
            "company": c["company"],
            "invoice_count": c["invoice_count"],
            "total_billed": _to_float(c["total_billed"]),
            "total_paid": _to_float(c["total_paid"]),
            "outstanding": _to_float(c["outstanding"]),
        }
        for c in sorted_clients
    ]


def get_aging_buckets(
    db: Session,
    user_id: int,
    as_of: date | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
) -> List[Dict[str, Any]]:
    """Compute accounts receivable aging buckets for unpaid balances."""
    today = as_of or date.today()
    refresh_overdue_statuses(db, user_id, as_of=today)

    stmt = _apply_invoice_date_filter(
        select(Invoice).where(
            Invoice.user_id == user_id,
            Invoice.status.in_(
                [
                    InvoiceStatus.UNPAID.value,
                    InvoiceStatus.PARTIAL.value,
                    InvoiceStatus.OVERDUE.value,
                ]
            ),
        ),
        start_date,
        end_date,
    )
    open_invoices = list(db.scalars(stmt).all())

    buckets = {
        "Current (Not Due)": {"count": 0, "amount": Decimal("0.00")},
        "1-30 Days Overdue": {"count": 0, "amount": Decimal("0.00")},
        "31-60 Days Overdue": {"count": 0, "amount": Decimal("0.00")},
        "60+ Days Overdue": {"count": 0, "amount": Decimal("0.00")},
    }

    for inv in open_invoices:
        due_delta = (today - inv.due_date).days
        bal = inv.balance_due
        if bal <= Decimal("0.00"):
            continue
        if due_delta <= 0:
            key = "Current (Not Due)"
        elif due_delta <= 30:
            key = "1-30 Days Overdue"
        elif due_delta <= 60:
            key = "31-60 Days Overdue"
        else:
            key = "60+ Days Overdue"
        buckets[key]["count"] += 1
        buckets[key]["amount"] += bal

    return [
        {"bucket": name, "count": data["count"], "amount": _to_float(data["amount"])}
        for name, data in buckets.items()
    ]


def get_payment_method_breakdown(
    db: Session,
    user_id: int,
    start_date: date | None = None,
    end_date: date | None = None,
) -> List[Dict[str, Any]]:
    """Summarize collected revenue by payment method."""
    stmt = _apply_payment_date_filter(
        select(Payment).where(Payment.user_id == user_id),
        start_date,
        end_date,
    )
    payments = list(db.scalars(stmt).all())
    grouped: Dict[str, Dict[str, Any]] = {}
    for pay in payments:
        entry = grouped.setdefault(
            pay.payment_method,
            {"payment_method": pay.payment_method, "count": 0, "amount": Decimal("0.00")},
        )
        entry["count"] += 1
        entry["amount"] += pay.amount

    return [
        {
            "payment_method": method,
            "count": info["count"],
            "amount": _to_float(info["amount"]),
        }
        for method, info in sorted(
            grouped.items(), key=lambda kv: kv[1]["amount"], reverse=True
        )
    ]


def build_financial_context_snapshot(db: Session, user_id: int) -> Dict[str, Any]:
    """Assemble a concise, 100%-real snapshot of user financials for Gemini AI grounding."""
    kpis = get_dashboard_kpis(db, user_id)
    monthly = get_monthly_revenue_series(db, user_id, months=12)
    status_breakdown = get_status_breakdown(db, user_id)
    top_clients = get_top_clients(db, user_id, limit=8)
    aging = get_aging_buckets(db, user_id)

    overdue_invoices = list(
        db.scalars(
            select(Invoice)
            .options(joinedload(Invoice.client))
            .where(Invoice.user_id == user_id, Invoice.status == InvoiceStatus.OVERDUE.value)
            .order_by(Invoice.due_date.asc())
            .limit(15)
        ).all()
    )

    today = date.today()
    overdue_details = [
        {
            "invoice_number": inv.invoice_number,
            "client_name": inv.client.name if inv.client else "Unknown",
            "company": inv.client.company if inv.client else None,
            "due_date": inv.due_date.isoformat(),
            "days_overdue": max(0, (today - inv.due_date).days),
            "total_amount": _to_float(inv.total_amount),
            "amount_paid": _to_float(inv.amount_paid),
            "balance_due": _to_float(inv.balance_due),
            "currency": inv.currency,
        }
        for inv in overdue_invoices
    ]

    recent_payments = list(
        db.scalars(
            select(Payment)
            .options(joinedload(Payment.invoice).joinedload(Invoice.client))
            .where(Payment.user_id == user_id)
            .order_by(Payment.payment_date.desc())
            .limit(10)
        ).all()
    )

    recent_payment_details = [
        {
            "invoice_number": p.invoice.invoice_number if p.invoice else "N/A",
            "client_name": p.invoice.client.name if p.invoice and p.invoice.client else "Unknown",
            "amount": _to_float(p.amount),
            "payment_date": p.payment_date.isoformat(),
            "payment_method": p.payment_method,
        }
        for p in recent_payments
    ]

    return {
        "as_of_date": today.isoformat(),
        "kpis": kpis,
        "monthly_revenue": monthly,
        "status_breakdown": status_breakdown,
        "top_clients": top_clients,
        "aging_buckets": aging,
        "overdue_invoices": overdue_details,
        "recent_payments": recent_payment_details,
    }


# ---------------------------------------------------------------------------
# Controlled Whitelisted Analytics Functions for Gemini Tool Calling
# ---------------------------------------------------------------------------


def _month_range(year: int, month: int) -> tuple[date, date]:
    start = date(year, month, 1)
    if month == 12:
        next_start = date(year + 1, 1, 1)
    else:
        next_start = date(year, month + 1, 1)
    return start, next_start


def _previous_year_month(year: int, month: int) -> tuple[int, int]:
    return (year - 1, 12) if month == 1 else (year, month - 1)


def _month_metrics(db: Session, user_id: int, year: int, month: int) -> Dict[str, Any]:
    start, next_start = _month_range(year, month)
    invoices = list(
        db.scalars(
            select(Invoice).where(
                Invoice.user_id == user_id,
                Invoice.status.notin_([InvoiceStatus.CANCELLED.value, InvoiceStatus.DRAFT.value]),
                Invoice.issue_date >= start,
                Invoice.issue_date < next_start,
            )
        ).all()
    )
    payments = list(
        db.scalars(
            select(Payment).where(
                Payment.user_id == user_id,
                Payment.payment_date >= start,
                Payment.payment_date < next_start,
            )
        ).all()
    )
    billed = sum((inv.total_amount for inv in invoices), Decimal("0.00"))
    collected = sum((p.amount for p in payments), Decimal("0.00"))
    return {
        "month": f"{year:04d}-{month:02d}",
        "month_label": start.strftime("%B %Y"),
        "invoice_count": len(invoices),
        "payment_count": len(payments),
        "billed_revenue": _to_float(billed),
        "earnings_received": _to_float(collected),
    }


def get_this_month_earnings(
    db: Session, user_id: int, as_of: date | None = None
) -> Dict[str, Any]:
    """Return deterministic earnings and billed revenue for the current calendar month."""
    today = as_of or date.today()
    return _month_metrics(db, user_id, today.year, today.month)


def compare_current_vs_previous_month(
    db: Session, user_id: int, as_of: date | None = None
) -> Dict[str, Any]:
    """Compare current month's billed revenue and collected earnings against previous month."""
    today = as_of or date.today()
    current = _month_metrics(db, user_id, today.year, today.month)
    py, pm = _previous_year_month(today.year, today.month)
    previous = _month_metrics(db, user_id, py, pm)

    rev_delta = round(current["billed_revenue"] - previous["billed_revenue"], 2)
    earn_delta = round(current["earnings_received"] - previous["earnings_received"], 2)

    rev_pct = (
        round((rev_delta / previous["billed_revenue"]) * 100.0, 1)
        if previous["billed_revenue"] > 0
        else None
    )
    earn_pct = (
        round((earn_delta / previous["earnings_received"]) * 100.0, 1)
        if previous["earnings_received"] > 0
        else None
    )

    return {
        "current_month": current,
        "previous_month": previous,
        "billed_revenue_change": rev_delta,
        "billed_revenue_change_pct": rev_pct,
        "earnings_received_change": earn_delta,
        "earnings_received_change_pct": earn_pct,
    }


def get_pending_and_unpaid_clients(db: Session, user_id: int) -> Dict[str, Any]:
    """Return total pending payments and clients with unpaid/partial/overdue balances."""
    refresh_overdue_statuses(db, user_id)
    open_invoices = list(
        db.scalars(
            select(Invoice)
            .options(joinedload(Invoice.client))
            .where(
                Invoice.user_id == user_id,
                Invoice.status.in_(
                    [
                        InvoiceStatus.UNPAID.value,
                        InvoiceStatus.PARTIAL.value,
                        InvoiceStatus.OVERDUE.value,
                    ]
                ),
            )
            .order_by(Invoice.due_date.asc())
        ).all()
    )

    by_client: Dict[int, Dict[str, Any]] = {}
    total_pending = Decimal("0.00")
    for inv in open_invoices:
        bal = inv.balance_due
        if bal <= Decimal("0.00"):
            continue
        total_pending += bal
        cid = inv.client_id
        if cid not in by_client:
            by_client[cid] = {
                "client_name": inv.client.name if inv.client else f"Client #{cid}",
                "company": inv.client.company if inv.client and inv.client.company else None,
                "open_invoices": 0,
                "outstanding_balance": Decimal("0.00"),
                "invoice_numbers": [],
            }
        by_client[cid]["open_invoices"] += 1
        by_client[cid]["outstanding_balance"] += bal
        by_client[cid]["invoice_numbers"].append(inv.invoice_number)

    clients_list = [
        {
            "client_name": entry["client_name"],
            "company": entry["company"],
            "open_invoices": entry["open_invoices"],
            "outstanding_balance": _to_float(entry["outstanding_balance"]),
            "invoice_numbers": entry["invoice_numbers"],
        }
        for entry in sorted(
            by_client.values(), key=lambda x: x["outstanding_balance"], reverse=True
        )
    ]

    return {
        "total_pending_amount": _to_float(total_pending),
        "open_invoice_count": len(open_invoices),
        "clients_with_unpaid_balances": clients_list,
    }


def get_overdue_invoices_report(
    db: Session, user_id: int, as_of: date | None = None
) -> Dict[str, Any]:
    """Return deterministic overdue invoice list, days overdue, and total overdue balance."""
    today = as_of or date.today()
    refresh_overdue_statuses(db, user_id, as_of=today)
    overdue = list(
        db.scalars(
            select(Invoice)
            .options(joinedload(Invoice.client))
            .where(Invoice.user_id == user_id, Invoice.status == InvoiceStatus.OVERDUE.value)
            .order_by(Invoice.due_date.asc())
        ).all()
    )
    total_overdue = sum((inv.balance_due for inv in overdue), Decimal("0.00"))
    items = [
        {
            "invoice_number": inv.invoice_number,
            "client_name": inv.client.name if inv.client else f"Client #{inv.client_id}",
            "company": inv.client.company if inv.client else None,
            "due_date": inv.due_date.isoformat(),
            "days_overdue": max(0, (today - inv.due_date).days),
            "total_amount": _to_float(inv.total_amount),
            "amount_paid": _to_float(inv.amount_paid),
            "balance_due": _to_float(inv.balance_due),
            "currency": inv.currency,
        }
        for inv in overdue
    ]
    return {
        "overdue_count": len(items),
        "total_overdue_amount": _to_float(total_overdue),
        "overdue_invoices": items,
    }


def get_highest_paying_clients(
    db: Session, user_id: int, limit: int = 5
) -> Dict[str, Any]:
    """Return top clients ranked by actual amount received (total_paid)."""
    top_all = get_top_clients(db, user_id, limit=50)
    ranked = sorted(top_all, key=lambda c: (c["total_paid"], c["total_billed"]), reverse=True)[:limit]
    return {"top_paying_clients": ranked}


def get_average_invoice_metrics(db: Session, user_id: int) -> Dict[str, Any]:
    """Return deterministic average, min, max invoice value and collection rate."""
    kpis = get_dashboard_kpis(db, user_id)
    non_draft = list(
        db.scalars(
            select(Invoice).where(
                Invoice.user_id == user_id,
                Invoice.status.notin_([InvoiceStatus.CANCELLED.value, InvoiceStatus.DRAFT.value]),
            )
        ).all()
    )
    totals = [float(inv.total_amount) for inv in non_draft]
    return {
        "active_invoice_count": len(totals),
        "average_invoice_value": kpis["avg_invoice_value"],
        "highest_invoice_value": round(max(totals), 2) if totals else 0.0,
        "lowest_invoice_value": round(min(totals), 2) if totals else 0.0,
        "total_billed": kpis["total_billed"],
        "total_received": kpis["total_revenue"],
        "collection_rate_pct": kpis["collection_rate_pct"],
    }


def build_monthly_business_insights_data(
    db: Session, user_id: int, as_of: date | None = None
) -> Dict[str, Any]:
    """Build deterministic monthly performance dataset for Feature 3 (AI Business Insights)."""
    today = as_of or date.today()
    kpis = get_dashboard_kpis(db, user_id)
    mom = compare_current_vs_previous_month(db, user_id, as_of=today)
    overdue = get_overdue_invoices_report(db, user_id, as_of=today)
    aging = get_aging_buckets(db, user_id, as_of=today)
    clients = get_top_clients(db, user_id, limit=5)
    methods = get_payment_method_breakdown(db, user_id)

    total_billed = kpis["total_billed"] or 0.0
    client_distribution = [
        {
            **c,
            "revenue_share_pct": round((c["total_billed"] / total_billed) * 100.0, 1)
            if total_billed > 0
            else 0.0,
        }
        for c in clients
    ]

    return {
        "as_of_date": today.isoformat(),
        "overall_kpis": kpis,
        "month_over_month_comparison": mom,
        "collection_performance": {
            "collection_rate_pct": kpis["collection_rate_pct"],
            "payment_methods": methods,
        },
        "outstanding_and_overdue": {
            "pending_amount": kpis["pending_amount"],
            "overdue_amount": overdue["total_overdue_amount"],
            "overdue_count": overdue["overdue_count"],
            "aging_buckets": aging,
            "overdue_invoices": overdue["overdue_invoices"][:10],
        },
        "client_revenue_distribution": client_distribution,
    }


def get_invoice_explanation_context(
    db: Session, user_id: int, invoice_id: int, as_of: date | None = None
) -> Dict[str, Any]:
    """Build deterministic line-by-line, tax, discount, and payment context for Feature 5."""
    from backend.invoice_service import get_invoice

    inv = get_invoice(db, user_id, invoice_id)
    if inv is None:
        raise ValueError("Invoice not found or access denied.")

    today = as_of or date.today()
    taxable_base = _to_float((inv.subtotal or Decimal("0.00")) - (inv.discount_amount or Decimal("0.00")))
    days_overdue = (
        max(0, (today - inv.due_date).days)
        if inv.status == InvoiceStatus.OVERDUE.value or (inv.balance_due > 0 and inv.due_date < today)
        else 0
    )

    return {
        "invoice_number": inv.invoice_number,
        "status": inv.status,
        "currency": inv.currency,
        "issue_date": inv.issue_date.isoformat(),
        "due_date": inv.due_date.isoformat(),
        "days_overdue": days_overdue,
        "client": {
            "name": inv.client.name if inv.client else "Unknown",
            "company": inv.client.company if inv.client else None,
            "tax_id": inv.client.tax_id if inv.client else None,
        },
        "line_items": [
            {
                "description": it.description,
                "quantity": float(it.quantity),
                "unit_price": _to_float(it.unit_price),
                "line_total": _to_float(it.line_total),
            }
            for it in inv.items
        ],
        "breakdown": {
            "subtotal": _to_float(inv.subtotal),
            "discount_amount": _to_float(inv.discount_amount),
            "taxable_amount_after_discount": taxable_base,
            "tax_rate_pct": float(inv.tax_rate),
            "tax_amount": _to_float(inv.tax_amount),
            "total_amount": _to_float(inv.total_amount),
            "amount_paid": _to_float(inv.amount_paid),
            "balance_due": _to_float(inv.balance_due),
        },
        "payments_applied": [
            {
                "payment_date": p.payment_date.isoformat(),
                "amount": _to_float(p.amount),
                "payment_method": p.payment_method,
                "reference": p.reference,
            }
            for p in inv.payments
        ],
        "notes": inv.notes,
        "terms": inv.terms,
    }
