"""Interactive Plotly financial charts in navy/blue SaaS styling."""

from __future__ import annotations

from typing import Any, Dict, List
import plotly.graph_objects as go

from utils.formatters import CURRENCY_SYMBOLS

NAVY = "#0F172A"
BLUE_PRIMARY = "#1E3A8A"
BLUE_ACCENT = "#2563EB"
BLUE_LIGHT = "#93C5FD"
GREEN = "#16A34A"
AMBER = "#D97706"
RED = "#DC2626"
SLATE = "#64748B"

STATUS_COLOR_MAP = {
    "paid": GREEN,
    "partial": AMBER,
    "unpaid": BLUE_ACCENT,
    "overdue": RED,
    "draft": "#94A3B8",
    "cancelled": "#CBD5E1",
}


def _symbol(currency: str) -> str:
    code = (currency or "INR").upper()
    return CURRENCY_SYMBOLS.get(code, f"{code} ")


def _base_layout(fig: go.Figure, title: str) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color=NAVY, family="sans-serif")),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=16, r=16, t=44, b=16),
        font=dict(color="#334155", size=12),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        height=340,
    )
    fig.update_xaxes(showgrid=False, linecolor="#E2E8F0", type="category")
    fig.update_yaxes(gridcolor="#F1F5F9", zerolinecolor="#E2E8F0")
    return fig


def monthly_earnings_line_chart(
    series: List[Dict[str, Any]], currency: str = "INR"
) -> go.Figure:
    """Line chart showing monthly collected earnings over time."""
    sym = _symbol(currency)
    months = [item["month"] for item in series]
    collected = [item["collected"] for item in series]

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            name="Earnings Received",
            x=months,
            y=collected,
            mode="lines+markers",
            line=dict(color=BLUE_PRIMARY, width=3, shape="spline"),
            marker=dict(size=8, color=BLUE_ACCENT, line=dict(width=2, color="#FFFFFF")),
            fill="tozeroy",
            fillcolor="rgba(37, 99, 235, 0.10)",
            hovertemplate=f"%{{x}}<br>Earnings: {sym}%{{y:,.2f}}<extra></extra>",
        )
    )
    return _base_layout(fig, "Monthly Earnings Trend")


def paid_vs_unpaid_donut(
    summary: List[Dict[str, Any]], currency: str = "INR"
) -> go.Figure:
    """Donut chart contrasting Paid vs. Unpaid invoice amounts."""
    sym = _symbol(currency)
    labels = [item["category"] for item in summary]
    values = [item["amount"] for item in summary]
    colors = [GREEN if "Paid" == lbl else AMBER for lbl in labels]

    fig = go.Figure(
        data=[
            go.Pie(
                labels=labels,
                values=values,
                hole=0.62,
                marker=dict(colors=colors, line=dict(color="#FFFFFF", width=2)),
                textinfo="label+percent",
                hovertemplate=f"%{{label}}<br>{sym}%{{value:,.2f}} (%{{percent}})<extra></extra>",
            )
        ]
    )
    return _base_layout(fig, "Paid vs. Unpaid Balance")


def monthly_invoice_generation_bar(
    series: List[Dict[str, Any]], currency: str = "INR"
) -> go.Figure:
    """Bar chart showing number of invoices generated each month."""
    sym = _symbol(currency)
    months = [item["month"] for item in series]
    counts = [item["invoice_count"] for item in series]
    billed = [item["billed_amount"] for item in series]

    fig = go.Figure(
        data=[
            go.Bar(
                name="Invoices Generated",
                x=months,
                y=counts,
                customdata=billed,
                marker_color=BLUE_ACCENT,
                marker_line_width=0,
                hovertemplate=(
                    f"%{{x}}<br>Invoices: %{{y}}<br>Total Billed: {sym}%{{customdata:,.2f}}<extra></extra>"
                ),
            )
        ]
    )
    fig.update_yaxes(dtick=1)
    return _base_layout(fig, "Monthly Invoice Generation")


def monthly_revenue_chart(series: List[Dict[str, Any]], currency: str = "INR") -> go.Figure:
    """Create grouped bar chart comparing monthly billed vs collected revenue."""
    sym = _symbol(currency)
    months = [item["month"] for item in series]
    billed = [item["billed"] for item in series]
    collected = [item["collected"] for item in series]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Billed",
            x=months,
            y=billed,
            marker_color=BLUE_LIGHT,
            hovertemplate=f"%{{x}}<br>Billed: {sym}%{{y:,.2f}}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Collected",
            x=months,
            y=collected,
            marker_color=BLUE_PRIMARY,
            hovertemplate=f"%{{x}}<br>Collected: {sym}%{{y:,.2f}}<extra></extra>",
        )
    )
    fig.update_layout(barmode="group")
    return _base_layout(fig, "Monthly Billed vs. Collected Revenue")


def quarterly_revenue_chart(series: List[Dict[str, Any]], currency: str = "INR") -> go.Figure:
    """Create grouped bar chart comparing quarterly billed vs collected revenue."""
    sym = _symbol(currency)
    quarters = [item["quarter"] for item in series]
    billed = [item["billed"] for item in series]
    collected = [item["collected"] for item in series]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Billed",
            x=quarters,
            y=billed,
            marker_color=BLUE_LIGHT,
            hovertemplate=f"%{{x}}<br>Billed: {sym}%{{y:,.2f}}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Collected",
            x=quarters,
            y=collected,
            marker_color=BLUE_PRIMARY,
            hovertemplate=f"%{{x}}<br>Collected: {sym}%{{y:,.2f}}<extra></extra>",
        )
    )
    fig.update_layout(barmode="group")
    return _base_layout(fig, "Quarterly Revenue Trends")


def invoice_status_donut(breakdown: List[Dict[str, Any]], currency: str = "INR") -> go.Figure:
    """Create a donut chart of invoice counts/amounts by status."""
    sym = _symbol(currency)
    labels = [item["status"].title() for item in breakdown]
    values = [item["total_amount"] for item in breakdown]
    colors = [STATUS_COLOR_MAP.get(item["status"], SLATE) for item in breakdown]

    fig = go.Figure(
        data=[
            go.Pie(
                labels=labels,
                values=values,
                hole=0.58,
                marker=dict(colors=colors, line=dict(color="#FFFFFF", width=2)),
                textinfo="label+percent",
                hovertemplate=f"%{{label}}<br>Amount: {sym}%{{value:,.2f}}<br>%{{percent}}<extra></extra>",
            )
        ]
    )
    return _base_layout(fig, "Invoice Value by Status")


def top_clients_bar(clients: List[Dict[str, Any]], currency: str = "INR") -> go.Figure:
    """Horizontal bar chart of top clients by billed vs paid amount."""
    sym = _symbol(currency)
    ordered = list(reversed(clients))
    names = [c["client_name"] for c in ordered]
    paid = [c["total_paid"] for c in ordered]
    outstanding = [c["outstanding"] for c in ordered]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Paid",
            y=names,
            x=paid,
            orientation="h",
            marker_color=BLUE_PRIMARY,
            hovertemplate=f"%{{y}}<br>Paid: {sym}%{{x:,.2f}}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Outstanding",
            y=names,
            x=outstanding,
            orientation="h",
            marker_color=AMBER,
            hovertemplate=f"%{{y}}<br>Outstanding: {sym}%{{x:,.2f}}<extra></extra>",
        )
    )
    fig.update_layout(barmode="stack")
    fig.update_xaxes(type="linear", gridcolor="#F1F5F9")
    fig.update_yaxes(showgrid=False)
    return _base_layout(fig, "Top 5 Clients by Revenue")


def aging_buckets_chart(buckets: List[Dict[str, Any]], currency: str = "INR") -> go.Figure:
    """Bar chart showing accounts receivable aging breakdown."""
    sym = _symbol(currency)
    labels = [b["bucket"] for b in buckets]
    amounts = [b["amount"] for b in buckets]
    bar_colors = [BLUE_ACCENT, AMBER, "#EA580C", RED]

    fig = go.Figure(
        data=[
            go.Bar(
                x=labels,
                y=amounts,
                marker_color=bar_colors[: len(labels)],
                hovertemplate=f"%{{x}}<br>Receivable: {sym}%{{y:,.2f}}<extra></extra>",
            )
        ]
    )
    return _base_layout(fig, "Accounts Receivable Aging")


def payment_methods_chart(methods: List[Dict[str, Any]], currency: str = "INR") -> go.Figure:
    """Bar chart of collections by payment method."""
    sym = _symbol(currency)
    labels = [m["payment_method"].replace("_", " ").title() for m in methods]
    amounts = [m["amount"] for m in methods]

    fig = go.Figure(
        data=[
            go.Bar(
                x=labels,
                y=amounts,
                marker_color=BLUE_PRIMARY,
                hovertemplate=f"%{{x}}<br>Collected: {sym}%{{y:,.2f}}<extra></extra>",
            )
        ]
    )
    return _base_layout(fig, "Collections by Payment Method")
