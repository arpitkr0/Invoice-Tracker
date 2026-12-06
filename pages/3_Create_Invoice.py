"""Dedicated Create Invoice Page."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import pandas as pd
import streamlit as st
from pydantic import ValidationError

from backend.client_service import list_clients
from backend.database import get_db
from backend.invoice_service import (
    compute_invoice_totals,
    create_invoice,
    generate_invoice_number,
)
from backend.schemas import InvoiceCreate, InvoiceItemCreate, InvoiceStatus
from components.sidebar import bootstrap_app, render_page_header
from utils.formatters import format_currency
from utils.validators import format_pydantic_error

user = bootstrap_app(page_title="Create Invoice")

render_page_header(
    "Create Invoice",
    "Build a new itemized invoice with automatic tax/discount calculations and persist directly to SQLite.",
)

_, nl_btn_col = st.columns([2.6, 1.4])
with nl_btn_col:
    if st.button("🪄 Create with Natural Language (AI)", use_container_width=True):
        st.switch_page("pages/7_AI_Financial_Assistant.py")

with get_db() as db:
    clients = list_clients(db, user.id)
    suggested_number = generate_invoice_number(db, user.id)

if not clients:
    st.warning("You need at least one client in your directory before creating an invoice.")
    if st.button("➕ Add Your First Client", type="primary"):
        st.switch_page("pages/4_Clients.py")
    st.stop()

client_lookup = {c.id: c for c in clients}
currencies = ["INR", "USD", "EUR", "GBP", "CAD", "AUD"]
default_curr_idx = currencies.index(user.default_currency) if user.default_currency in currencies else 0

with st.container(border=True):
    c_col1, c_col2, c_col3 = st.columns([1.4, 1, 1])
    with c_col1:
        selected_client_id = st.selectbox(
            "Client *",
            options=[c.id for c in clients],
            format_func=lambda cid: (
                f"{client_lookup[cid].name} ({client_lookup[cid].company})"
                if client_lookup[cid].company
                else client_lookup[cid].name
            ),
            key="create_inv_client",
        )
    with c_col2:
        inv_number = st.text_input("Invoice Number", value=suggested_number)
    with c_col3:
        inv_currency = st.selectbox("Currency", currencies, index=default_curr_idx)

    default_terms = client_lookup[selected_client_id].payment_terms_days
    d_col1, d_col2, d_col3, d_col4 = st.columns(4)
    with d_col1:
        issue_dt = st.date_input("Issue Date", value=date.today(), key="create_issue_dt")
    with d_col2:
        due_dt = st.date_input(
            "Due Date",
            value=issue_dt + timedelta(days=default_terms),
            key="create_due_dt",
        )
    with d_col3:
        tax_rate = st.number_input("Tax / GST Rate (%)", min_value=0.0, max_value=100.0, value=18.0, step=0.5)
    with d_col4:
        discount_amt = st.number_input("Discount Amount", min_value=0.0, value=0.0, step=100.0)

st.markdown("##### Line Items")
st.caption("Add, edit, or delete line items directly in the table below.")
default_items_df = pd.DataFrame(
    [{"Description": "Consulting & Development Services", "Quantity": 1.0, "Unit Price": 25000.0}]
)
edited_df = st.data_editor(
    default_items_df,
    num_rows="dynamic",
    use_container_width=True,
    column_config={
        "Description": st.column_config.TextColumn("Description", required=True, width="large"),
        "Quantity": st.column_config.NumberColumn("Quantity", min_value=0.01, step=1.0, required=True),
        "Unit Price": st.column_config.NumberColumn("Unit Price", min_value=0.0, step=100.0, required=True),
    },
    key="create_items_editor",
)

parsed_items: list[InvoiceItemCreate] = []
parse_errors: list[str] = []
for idx, row in edited_df.iterrows():
    desc = str(row.get("Description") or "").strip()
    qty = row.get("Quantity")
    price = row.get("Unit Price")
    if not desc and pd.isna(qty) and pd.isna(price):
        continue
    try:
        parsed_items.append(
            InvoiceItemCreate(
                description=desc,
                quantity=Decimal(str(qty if not pd.isna(qty) else 0)),
                unit_price=Decimal(str(price if not pd.isna(price) else 0)),
            )
        )
    except (ValidationError, Exception) as exc:
        parse_errors.append(f"Row {idx + 1}: {exc}")

if parsed_items and not parse_errors:
    try:
        sub, tax_a, disc_a, tot_a, _ = compute_invoice_totals(
            parsed_items,
            Decimal(str(tax_rate)),
            Decimal(str(discount_amt)),
        )
        with st.container(border=True):
            p1, p2, p3, p4 = st.columns(4)
            p1.metric("Subtotal", format_currency(sub, inv_currency))
            p2.metric("Discount", format_currency(disc_a, inv_currency))
            p3.metric(f"Tax ({tax_rate:g}%)", format_currency(tax_a, inv_currency))
            p4.metric("Grand Total", format_currency(tot_a, inv_currency))
    except ValueError as exc:
        st.warning(str(exc))

n_col1, n_col2 = st.columns(2)
with n_col1:
    notes = st.text_area("Notes (visible on PDF)", placeholder="Thank you for your business!")
with n_col2:
    terms = st.text_area(
        "Payment Terms",
        value=f"Net {default_terms} days. Please reference invoice number on payment.",
    )

save_as_draft = st.checkbox("Save as Draft instead of Unpaid")
b1, b2 = st.columns([2, 1])
with b1:
    if st.button("Create Invoice", type="primary", use_container_width=True):
        if parse_errors:
            st.error("Please fix line item errors: " + " | ".join(parse_errors))
        elif not parsed_items:
            st.error("Please add at least one valid line item.")
        else:
            try:
                payload = InvoiceCreate(
                    client_id=selected_client_id,
                    invoice_number=inv_number.strip() or None,
                    issue_date=issue_dt,
                    due_date=due_dt,
                    currency=inv_currency,
                    tax_rate=Decimal(str(tax_rate)),
                    discount_amount=Decimal(str(discount_amt)),
                    status=InvoiceStatus.DRAFT if save_as_draft else InvoiceStatus.UNPAID,
                    notes=notes or None,
                    terms=terms or None,
                    items=parsed_items,
                )
                with get_db() as db:
                    created = create_invoice(db, user.id, payload)
                st.success(f"Invoice **{created.invoice_number}** created successfully!")
            except ValidationError as exc:
                st.error(format_pydantic_error(exc))
            except ValueError as exc:
                st.error(str(exc))
with b2:
    if st.button("View All Invoices", use_container_width=True):
        st.switch_page("pages/2_Invoices.py")
