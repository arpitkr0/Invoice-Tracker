"""SmartInvoice AI - Main Dashboard Page."""

from __future__ import annotations

from datetime import date
import pandas as pd
import streamlit as st

from backend.analytics_service import (
    get_dashboard_kpis,
    get_monthly_invoice_generation_series,
    get_monthly_revenue_series,
    get_paid_vs_unpaid_summary,
    get_recent_activity,
    get_top_clients,
)
from backend.database import get_db
from components.charts import (
    monthly_earnings_line_chart,
    monthly_invoice_generation_bar,
    paid_vs_unpaid_donut,
    top_clients_bar,
)
from components.kpi_cards import render_kpi_row
from components.sidebar import bootstrap_app, render_page_header
from utils.formatters import format_currency, format_date, humanize_payment_method
from utils.seed_data import seed_sample_workspace_data

user = bootstrap_app(page_title="Dashboard")
currency = user.default_currency or "INR"

render_page_header(
    "Dashboard",
    "Real-time financial overview of your invoices, collections, pending balances, and client revenue.",
)

# Quick Action Bar
qa1, qa2, qa3, qa4 = st.columns(4)
with qa1:
    if st.button("➕ Create Invoice", type="primary", use_container_width=True):
        st.switch_page("pages/3_Create_Invoice.py")
with qa2:
    if st.button("💳 Record Payment", use_container_width=True):
        st.switch_page("pages/5_Payments.py")
with qa3:
    if st.button("👥 Add / View Clients", use_container_width=True):
        st.switch_page("pages/4_Clients.py")
with qa4:
    if st.button("✨ AI Financial Assistant", use_container_width=True):
        st.switch_page("pages/7_AI_Financial_Assistant.py")

st.markdown("")

# Fetch live metrics from SQLite via backend services
with get_db() as db:
    kpis = get_dashboard_kpis(db, user.id)
    monthly_series = get_monthly_revenue_series(db, user.id, months=12)
    monthly_gen_series = get_monthly_invoice_generation_series(db, user.id, months=12)
    paid_vs_unpaid = get_paid_vs_unpaid_summary(db, user.id)
    top_clients = get_top_clients(db, user.id, limit=5)
    activity = get_recent_activity(db, user.id, limit=5)

# 6 Required KPI Cards (2 rows of 3 for balanced SaaS layout)
render_kpi_row(
    [
        {
            "label": "Total Revenue",
            "value": format_currency(kpis["total_billed"], currency),
            "delta": f"Avg {format_currency(kpis['avg_invoice_value'], currency)} per invoice",
            "tone": "neutral",
        },
        {
            "label": "Amount Received",
            "value": format_currency(kpis["total_revenue"], currency),
            "delta": f"{kpis['collection_rate_pct']}% collection rate",
            "tone": "positive",
        },
        {
            "label": "Pending Payments",
            "value": format_currency(kpis["pending_amount"], currency),
            "delta": f"{kpis['unpaid_count'] + kpis['partial_count'] + kpis['overdue_count']} open invoice(s)",
            "tone": "warning" if kpis["pending_amount"] > 0 else "positive",
        },
    ]
)

st.markdown("")

render_kpi_row(
    [
        {
            "label": "Overdue Amount",
            "value": format_currency(kpis["overdue_amount"], currency),
            "delta": f"{kpis['overdue_count']} overdue invoice(s)",
            "tone": "danger" if kpis["overdue_count"] > 0 else "positive",
        },
        {
            "label": "Total Invoices",
            "value": str(kpis["total_invoices"]),
            "delta": f"{kpis['paid_count']} paid • {kpis['draft_count']} draft",
            "tone": "neutral",
        },
        {
            "label": "Total Clients",
            "value": str(kpis["client_count"]),
            "delta": "Active customer directory",
            "tone": "neutral",
        },
    ]
)

st.markdown("")

# Global Empty State when workspace has no invoices or clients
if kpis["total_invoices"] == 0 and kpis["client_count"] == 0:
    with st.container(border=True):
        st.markdown("#### Welcome to SmartInvoice AI")
        st.write(
            "Your workspace has no clients or invoices yet. Create your first client and invoice to see live charts, "
            "or populate sample INR records into SQLite to explore the dashboard immediately."
        )
        e1, e2, _ = st.columns([1, 1.3, 1.5])
        with e1:
            if st.button("Add Your First Client", type="primary", use_container_width=True):
                st.switch_page("pages/4_Clients.py")
        with e2:
            if st.button("Load Sample Workspace Data", use_container_width=True):
                with get_db() as db:
                    res = seed_sample_workspace_data(db, user.id)
                if res["seeded"]:
                    st.success(res["message"])
                    st.rerun()
                else:
                    st.info(res["message"])
    st.stop()

# ---------------------------------------------------------------------------
# CHARTS (2x2 Grid)
# ---------------------------------------------------------------------------
c1_left, c1_right = st.columns([1.45, 1])
with c1_left:
    with st.container(border=True):
        has_earnings = any(item["collected"] > 0 for item in monthly_series)
        if has_earnings:
            st.plotly_chart(
                monthly_earnings_line_chart(monthly_series, currency=currency),
                use_container_width=True,
            )
        else:
            st.markdown("##### Monthly Earnings Trend")
            st.info("No payments recorded yet. Record a payment to plot monthly earnings.")

with c1_right:
    with st.container(border=True):
        if paid_vs_unpaid:
            st.plotly_chart(
                paid_vs_unpaid_donut(paid_vs_unpaid, currency=currency),
                use_container_width=True,
            )
        else:
            st.markdown("##### Paid vs. Unpaid Balance")
            st.info("Create and finalize an invoice to view Paid vs. Unpaid distribution.")

c2_left, c2_right = st.columns(2)
with c2_left:
    with st.container(border=True):
        if monthly_gen_series:
            st.plotly_chart(
                monthly_invoice_generation_bar(monthly_gen_series, currency=currency),
                use_container_width=True,
            )
        else:
            st.markdown("##### Monthly Invoice Generation")
            st.info("No invoices generated yet.")

with c2_right:
    with st.container(border=True):
        if top_clients:
            st.plotly_chart(
                top_clients_bar(top_clients, currency=currency),
                use_container_width=True,
            )
        else:
            st.markdown("##### Top 5 Clients by Revenue")
            st.info("Finalize client invoices to view top revenue contributors.")

# ---------------------------------------------------------------------------
# RECENT ACTIVITY
# ---------------------------------------------------------------------------
st.subheader("Recent Activity")

act_left, act_right = st.columns(2)
with act_left:
    with st.container(border=True):
        st.markdown("##### Recently Created Invoices")
        recent_invoices = activity["recent_invoices"]
        if recent_invoices:
            inv_df = pd.DataFrame(
                [
                    {
                        "Invoice #": inv.invoice_number,
                        "Client": inv.client.name if inv.client else f"Client #{inv.client_id}",
                        "Status": inv.status.title(),
                        "Total": format_currency(inv.total_amount, inv.currency),
                        "Issued": format_date(inv.issue_date),
                    }
                    for inv in recent_invoices
                ]
            )
            st.dataframe(inv_df, use_container_width=True, hide_index=True)
        else:
            st.info("No invoices created yet.")

with act_right:
    with st.container(border=True):
        st.markdown("##### Recently Received Payments")
        recent_payments = activity["recent_payments"]
        if recent_payments:
            pay_df = pd.DataFrame(
                [
                    {
                        "Date": format_date(pay.payment_date),
                        "Invoice #": pay.invoice.invoice_number if pay.invoice else f"#{pay.invoice_id}",
                        "Client": pay.invoice.client.name if pay.invoice and pay.invoice.client else "-",
                        "Method": humanize_payment_method(pay.payment_method),
                        "Amount": format_currency(
                            pay.amount, pay.invoice.currency if pay.invoice else currency
                        ),
                    }
                    for pay in recent_payments
                ]
            )
            st.dataframe(pay_df, use_container_width=True, hide_index=True)
        else:
            st.info("No payments received yet.")

with st.container(border=True):
    st.markdown("##### Upcoming Payment Deadlines")
    deadlines = activity["upcoming_deadlines"]
    if deadlines:
        today = date.today()
        deadline_rows = []
        for inv in deadlines:
            delta_days = (inv.due_date - today).days
            if delta_days < 0:
                urgency = f"Overdue by {abs(delta_days)} day(s)"
            elif delta_days == 0:
                urgency = "Due Today"
            else:
                urgency = f"Due in {delta_days} day(s)"
            deadline_rows.append(
                {
                    "Invoice #": inv.invoice_number,
                    "Client": inv.client.name if inv.client else f"Client #{inv.client_id}",
                    "Due Date": format_date(inv.due_date),
                    "Timeline": urgency,
                    "Status": inv.status.title(),
                    "Balance Due": format_currency(inv.balance_due, inv.currency),
                }
            )
        st.dataframe(pd.DataFrame(deadline_rows), use_container_width=True, hide_index=True)
    else:
        st.success("No upcoming or overdue payment deadlines.")
