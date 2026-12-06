"""Earnings & Financial Analytics Page."""

from __future__ import annotations

from datetime import date, timedelta
import pandas as pd
import streamlit as st

from backend.analytics_service import (
    get_aging_buckets,
    get_dashboard_kpis,
    get_monthly_revenue_series,
    get_overdue_statistics,
    get_payment_method_breakdown,
    get_quarterly_revenue_series,
    get_status_breakdown,
    get_top_clients,
)
from backend.database import get_db
from backend.invoice_service import list_invoices
from backend.payment_service import list_payments
from components.charts import (
    aging_buckets_chart,
    invoice_status_donut,
    monthly_earnings_line_chart,
    monthly_revenue_chart,
    payment_methods_chart,
    quarterly_revenue_chart,
    top_clients_bar,
)
from components.kpi_cards import render_kpi_row
from components.sidebar import bootstrap_app, render_page_header
from components.tables import invoices_to_dataframe, payments_to_dataframe
from utils.formatters import format_currency

user = bootstrap_app(page_title="Earnings & Analytics")
currency = user.default_currency or "INR"

render_page_header(
    "Earnings & Analytics",
    "Analyze invoiced, collected, and outstanding revenue across monthly/quarterly trends, client distribution, overdue risk, and CSV reports.",
)

# Date Range Filters
today = date.today()
df1, df2, df3 = st.columns([1.4, 1, 1])
with df1:
    preset = st.selectbox(
        "Date Preset",
        ["All Time", "Last 30 Days", "Last 90 Days", "Year to Date", "Custom Range"],
        index=0,
    )

preset_start: date | None = None
preset_end: date | None = None
if preset == "Last 30 Days":
    preset_start, preset_end = today - timedelta(days=30), today
elif preset == "Last 90 Days":
    preset_start, preset_end = today - timedelta(days=90), today
elif preset == "Year to Date":
    preset_start, preset_end = date(today.year, 1, 1), today

with df2:
    start_date = st.date_input(
        "From Date",
        value=preset_start,
        disabled=(preset != "Custom Range"),
        key="analytics_start_date",
    )
with df3:
    end_date = st.date_input(
        "To Date",
        value=preset_end,
        disabled=(preset != "Custom Range"),
        key="analytics_end_date",
    )

if start_date and end_date and end_date < start_date:
    st.error("To Date cannot be earlier than From Date.")
    st.stop()

with st.spinner("Computing real-time SQLite analytics..."):
    with get_db() as db:
        kpis = get_dashboard_kpis(db, user.id, start_date=start_date, end_date=end_date)
        overdue_stats = get_overdue_statistics(db, user.id, start_date=start_date, end_date=end_date)
        monthly_series = get_monthly_revenue_series(
            db, user.id, months=0, start_date=start_date, end_date=end_date
        )
        quarterly_series = get_quarterly_revenue_series(
            db, user.id, start_date=start_date, end_date=end_date
        )
        status_breakdown = get_status_breakdown(db, user.id, start_date=start_date, end_date=end_date)
        top_clients = get_top_clients(db, user.id, limit=25, start_date=start_date, end_date=end_date)
        aging_buckets = get_aging_buckets(db, user.id, start_date=start_date, end_date=end_date)
        method_breakdown = get_payment_method_breakdown(
            db, user.id, start_date=start_date, end_date=end_date
        )
        invoices = list_invoices(db, user.id, start_date=start_date, end_date=end_date)
        payments = list_payments(db, user.id)
        if start_date:
            payments = [p for p in payments if p.payment_date >= start_date]
        if end_date:
            payments = [p for p in payments if p.payment_date <= end_date]

# Core Analytics KPIs
render_kpi_row(
    [
        {
            "label": "Total Invoiced Amount",
            "value": format_currency(kpis["total_billed"], currency),
            "delta": f"{kpis['active_invoices']} active invoice(s)",
            "tone": "neutral",
        },
        {
            "label": "Total Collected Amount",
            "value": format_currency(kpis["total_revenue"], currency),
            "delta": f"{kpis['collection_rate_pct']}% collection rate",
            "tone": "positive",
        },
        {
            "label": "Total Outstanding",
            "value": format_currency(kpis["pending_amount"], currency),
            "delta": f"Avg invoice: {format_currency(kpis['avg_invoice_value'], currency)}",
            "tone": "warning" if kpis["pending_amount"] > 0 else "positive",
        },
        {
            "label": "Overdue Statistics",
            "value": format_currency(overdue_stats["overdue_amount"], currency),
            "delta": (
                f"{overdue_stats['overdue_count']} overdue ({overdue_stats['overdue_rate_pct']}%) • "
                f"Avg {overdue_stats['avg_days_overdue']}d"
            ),
            "tone": "danger" if overdue_stats["overdue_count"] > 0 else "positive",
        },
    ]
)

st.markdown("")

if kpis["total_invoices"] == 0 and not payments:
    st.info("No invoice or payment records match the selected date range.")
    st.stop()

# Monthly & Quarterly Revenue Trends
t1, t2 = st.columns(2)
with t1:
    with st.container(border=True):
        if monthly_series:
            st.plotly_chart(monthly_revenue_chart(monthly_series, currency), use_container_width=True)
        else:
            st.info("No monthly data available in this period.")
with t2:
    with st.container(border=True):
        if quarterly_series:
            st.plotly_chart(quarterly_revenue_chart(quarterly_series, currency), use_container_width=True)
        else:
            st.info("No quarterly data available in this period.")

c1, c2 = st.columns([1.45, 1])
with c1:
    with st.container(border=True):
        if any(item["collected"] > 0 for item in monthly_series):
            st.plotly_chart(monthly_earnings_line_chart(monthly_series, currency), use_container_width=True)
        else:
            st.info("Record payments to visualize your monthly collected earnings trend.")
with c2:
    with st.container(border=True):
        if status_breakdown:
            st.plotly_chart(invoice_status_donut(status_breakdown, currency), use_container_width=True)
        else:
            st.info("No invoice status data in this period.")

c3, c4 = st.columns(2)
with c3:
    with st.container(border=True):
        st.plotly_chart(aging_buckets_chart(aging_buckets, currency), use_container_width=True)
with c4:
    with st.container(border=True):
        if method_breakdown:
            st.plotly_chart(payment_methods_chart(method_breakdown, currency), use_container_width=True)
        else:
            st.info("Record payments to view collection method breakdown.")

# Client-wise Revenue
clients_df = pd.DataFrame()
if top_clients:
    with st.container(border=True):
        st.plotly_chart(top_clients_bar(top_clients[:10], currency), use_container_width=True)
        clients_df = pd.DataFrame(
            [
                {
                    "Client": item["client_name"],
                    "Company": item["company"],
                    "Invoices": item["invoice_count"],
                    "Total Billed": format_currency(item["total_billed"], currency),
                    "Collected": format_currency(item["total_paid"], currency),
                    "Outstanding": format_currency(item["outstanding"], currency),
                }
                for item in top_clients
            ]
        )
        st.dataframe(clients_df, use_container_width=True, hide_index=True)

# CSV Exports
st.subheader("Export Financial Reports (CSV)")
exp1, exp2, exp3 = st.columns(3)
with exp1:
    inv_csv = invoices_to_dataframe(invoices).to_csv(index=False).encode("utf-8")
    st.download_button(
        "⬇️ Export Invoices CSV",
        data=inv_csv,
        file_name="smartinvoice_invoices.csv",
        mime="text/csv",
        use_container_width=True,
    )
with exp2:
    pay_csv = payments_to_dataframe(payments).to_csv(index=False).encode("utf-8")
    st.download_button(
        "⬇️ Export Payments CSV",
        data=pay_csv,
        file_name="smartinvoice_payments.csv",
        mime="text/csv",
        use_container_width=True,
    )
with exp3:
    client_csv = clients_df.to_csv(index=False).encode("utf-8") if not clients_df.empty else b"Client,Invoices,Total Billed,Collected,Outstanding\n"
    st.download_button(
        "⬇️ Export Client Revenue CSV",
        data=client_csv,
        file_name="smartinvoice_client_revenue.csv",
        mime="text/csv",
        use_container_width=True,
    )
