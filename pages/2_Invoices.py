"""Invoices Management Page: List, Filter, View, Edit, Delete & PDF Export."""

from __future__ import annotations

from decimal import Decimal
import pandas as pd
import streamlit as st
from pydantic import ValidationError

from backend.client_service import list_clients
from backend.database import get_db
from backend.invoice_service import (
    delete_invoice,
    get_invoice,
    list_invoices,
    update_invoice,
    update_invoice_status,
)
from backend.pdf_service import generate_invoice_pdf
from backend.schemas import InvoiceItemCreate, InvoiceStatus, InvoiceUpdate
from components.sidebar import bootstrap_app, render_page_header
from components.tables import invoices_to_dataframe
from utils.formatters import (
    format_currency,
    format_date,
    humanize_payment_method,
    status_badge_html,
)
from utils.validators import format_pydantic_error

user = bootstrap_app(page_title="Invoices")

render_page_header(
    "Invoices",
    "Search, filter by client/date/status, inspect billing & payment history, edit safely, and export PDFs.",
)

_, top_r = st.columns([3, 1])
with top_r:
    if st.button("➕ Create New Invoice", type="primary", use_container_width=True):
        st.switch_page("pages/3_Create_Invoice.py")

with get_db() as db:
    clients = list_clients(db, user.id)

tab_list, tab_edit = st.tabs(["All Invoices", "Edit Invoice"])

with tab_list:
    f1, f2, f3, f4, f5 = st.columns([1.4, 1, 1.1, 0.85, 0.85])
    with f1:
        search_q = st.text_input("Search", placeholder="Invoice # or client name")
    with f2:
        status_filter = st.selectbox(
            "Payment Status",
            ["all", "unpaid", "partial", "overdue", "paid", "draft", "cancelled"],
            format_func=lambda s: "All Statuses" if s == "all" else s.title(),
        )
    with f3:
        client_options = {0: "All Clients"} | {
            c.id: f"{c.name} ({c.company})" if c.company else c.name for c in clients
        }
        selected_client_filter = st.selectbox(
            "Client",
            options=list(client_options.keys()),
            format_func=lambda cid: client_options[cid],
        )
    with f4:
        filter_start_date = st.date_input("From Date", value=None, key="inv_filter_start")
    with f5:
        filter_end_date = st.date_input("To Date", value=None, key="inv_filter_end")

    if filter_start_date and filter_end_date and filter_end_date < filter_start_date:
        st.warning("To Date cannot be earlier than From Date.")
        invoices = []
    else:
        with get_db() as db:
            invoices = list_invoices(
                db,
                user.id,
                status=status_filter,
                client_id=selected_client_filter if selected_client_filter != 0 else None,
                search=search_q,
                start_date=filter_start_date,
                end_date=filter_end_date,
            )

    if not invoices:
        st.info("No invoices match the current filters. Click **Create New Invoice** to add one.")
    else:
        df = invoices_to_dataframe(invoices)
        st.dataframe(df, use_container_width=True, hide_index=True)

        st.markdown("---")
        st.subheader("View Invoice & Actions")
        inv_map = {
            inv.id: (
                f"{inv.invoice_number} — {inv.client.name if inv.client else 'Client'} "
                f"({format_currency(inv.total_amount, inv.currency)} • {inv.status.upper()})"
            )
            for inv in invoices
        }
        chosen_id = st.selectbox(
            "Select an invoice to view, download PDF, or manage",
            options=list(inv_map.keys()),
            format_func=lambda iid: inv_map[iid],
            key="inspect_invoice_select",
        )

        with get_db() as db:
            detail = get_invoice(db, user.id, chosen_id)

        if detail is not None:
            left_info, right_actions = st.columns([1.65, 1])
            with left_info:
                with st.container(border=True):
                    st.markdown(
                        f"#### {detail.invoice_number} &nbsp; {status_badge_html(detail.status)}",
                        unsafe_allow_html=True,
                    )
                    client_display = detail.client.name if detail.client else "Unknown"
                    if detail.client and detail.client.company:
                        client_display += f" — {detail.client.company}"
                    st.write(f"**Bill To:** {client_display}")
                    st.write(
                        f"**Issue Date:** {format_date(detail.issue_date)} &nbsp;|&nbsp; "
                        f"**Due Date:** {format_date(detail.due_date)} &nbsp;|&nbsp; "
                        f"**Currency:** {detail.currency}"
                    )

                    items_df = pd.DataFrame(
                        [
                            {
                                "Description": it.description,
                                "Qty": float(it.quantity),
                                "Unit Price": format_currency(it.unit_price, detail.currency),
                                "Line Total": format_currency(it.line_total, detail.currency),
                            }
                            for it in detail.items
                        ]
                    )
                    st.dataframe(items_df, use_container_width=True, hide_index=True)

                    t1, t2, t3, t4, t5 = st.columns(5)
                    t1.metric("Subtotal", format_currency(detail.subtotal, detail.currency))
                    t2.metric("Discount", format_currency(detail.discount_amount, detail.currency))
                    t3.metric(
                        f"Tax ({float(detail.tax_rate):g}%)",
                        format_currency(detail.tax_amount, detail.currency),
                    )
                    t4.metric("Total", format_currency(detail.total_amount, detail.currency))
                    t5.metric("Balance Due", format_currency(detail.balance_due, detail.currency))

                    if detail.notes or detail.terms:
                        st.markdown("---")
                        if detail.notes:
                            st.caption(f"**Notes:** {detail.notes}")
                        if detail.terms:
                            st.caption(f"**Payment Terms:** {detail.terms}")

                    if detail.payments:
                        st.markdown("##### Payment History")
                        pay_df = pd.DataFrame(
                            [
                                {
                                    "Date": format_date(p.payment_date),
                                    "Method": humanize_payment_method(p.payment_method),
                                    "Reference": p.reference or "-",
                                    "Amount": format_currency(p.amount, detail.currency),
                                }
                                for p in detail.payments
                            ]
                        )
                        st.dataframe(pay_df, use_container_width=True, hide_index=True)

            with right_actions:
                with st.container(border=True):
                    st.markdown("##### Actions")
                    pdf_bytes = generate_invoice_pdf(detail, issuer=user)
                    st.download_button(
                        label="📄 Download PDF Invoice",
                        data=pdf_bytes,
                        file_name=f"{detail.invoice_number}.pdf",
                        mime="application/pdf",
                        type="primary",
                        use_container_width=True,
                    )

                    if detail.status == "draft":
                        if st.button("Send / Mark Unpaid", use_container_width=True):
                            try:
                                with get_db() as db:
                                    update_invoice_status(db, user.id, detail.id, InvoiceStatus.UNPAID)
                                st.success("Invoice marked as unpaid.")
                                st.rerun()
                            except ValueError as exc:
                                st.error(str(exc))

                    if detail.status in {"unpaid", "partial", "overdue"}:
                        if st.button("💳 Record Payment", use_container_width=True):
                            st.session_state["preselected_payment_invoice_id"] = detail.id
                            st.switch_page("pages/5_Payments.py")

                    if detail.status not in {"cancelled", "paid"} and detail.amount_paid == Decimal("0.00"):
                        if st.button("Cancel Invoice", use_container_width=True):
                            try:
                                with get_db() as db:
                                    update_invoice_status(db, user.id, detail.id, InvoiceStatus.CANCELLED)
                                st.success("Invoice cancelled.")
                                st.rerun()
                            except ValueError as exc:
                                st.error(str(exc))

                    st.markdown("---")
                    if detail.payments:
                        st.warning(
                            f"This invoice has {len(detail.payments)} recorded payment(s). "
                            "Deleting it permanently removes the invoice and its payment records."
                        )
                    confirm_del = st.checkbox("Confirm permanent delete", key=f"del_chk_{detail.id}")
                    if st.button("🗑️ Delete Invoice", disabled=not confirm_del, use_container_width=True):
                        with get_db() as db:
                            delete_invoice(db, user.id, detail.id, allow_cascade_payments=True)
                        st.success(f"Deleted {detail.invoice_number}.")
                        st.rerun()

with tab_edit:
    with get_db() as db:
        editable_invoices = list_invoices(db, user.id)

    if not editable_invoices or not clients:
        st.info("No invoices available to edit.")
    else:
        edit_map = {
            inv.id: f"{inv.invoice_number} — {inv.client.name if inv.client else 'Client'} ({inv.status.upper()})"
            for inv in editable_invoices
        }
        edit_id = st.selectbox(
            "Select Invoice to Edit",
            options=list(edit_map.keys()),
            format_func=lambda iid: edit_map[iid],
            key="edit_invoice_selector",
        )
        with get_db() as db:
            target = get_invoice(db, user.id, edit_id)

        if target is not None:
            if target.status == "cancelled":
                st.warning("Cancelled invoices cannot be edited.")
            else:
                has_payments = bool(target.payments) or target.amount_paid > Decimal("0.00")
                if has_payments:
                    st.info(
                        f"**Payment History Protected:** {format_currency(target.amount_paid, target.currency)} "
                        f"received across {len(target.payments)} payment(s). Editing line items or dates preserves all "
                        "recorded payments and recalculates your status automatically."
                    )

                ec1, ec2, ec3 = st.columns(3)
                client_ids = [c.id for c in clients]
                client_names = {c.id: c.name for c in clients}
                with ec1:
                    ed_client = st.selectbox(
                        "Client",
                        options=client_ids,
                        index=client_ids.index(target.client_id) if target.client_id in client_ids else 0,
                        format_func=lambda cid: client_names[cid],
                        key=f"ed_client_{target.id}",
                    )
                with ec2:
                    ed_issue = st.date_input("Issue Date", value=target.issue_date, key=f"ed_issue_{target.id}")
                with ec3:
                    ed_due = st.date_input("Due Date", value=target.due_date, key=f"ed_due_{target.id}")

                ec4, ec5, ec6 = st.columns(3)
                currencies = ["INR", "USD", "EUR", "GBP", "CAD", "AUD"]
                with ec4:
                    ed_curr = st.selectbox(
                        "Currency",
                        currencies,
                        index=currencies.index(target.currency) if target.currency in currencies else 0,
                        disabled=has_payments,
                        key=f"ed_curr_{target.id}",
                    )
                with ec5:
                    ed_tax = st.number_input(
                        "Tax Rate (%)",
                        min_value=0.0,
                        max_value=100.0,
                        value=float(target.tax_rate),
                        step=0.5,
                        key=f"ed_tax_{target.id}",
                    )
                with ec6:
                    ed_disc = st.number_input(
                        "Discount Amount",
                        min_value=0.0,
                        value=float(target.discount_amount),
                        step=100.0,
                        key=f"ed_disc_{target.id}",
                    )

                existing_items_df = pd.DataFrame(
                    [
                        {
                            "Description": it.description,
                            "Quantity": float(it.quantity),
                            "Unit Price": float(it.unit_price),
                        }
                        for it in target.items
                    ]
                )
                edited_existing_df = st.data_editor(
                    existing_items_df,
                    num_rows="dynamic",
                    use_container_width=True,
                    column_config={
                        "Description": st.column_config.TextColumn("Description", required=True, width="large"),
                        "Quantity": st.column_config.NumberColumn("Quantity", min_value=0.01, step=1.0, required=True),
                        "Unit Price": st.column_config.NumberColumn("Unit Price", min_value=0.0, step=100.0, required=True),
                    },
                    key=f"ed_items_{target.id}",
                )

                en1, en2 = st.columns(2)
                with en1:
                    ed_notes = st.text_area("Notes", value=target.notes or "", key=f"ed_notes_{target.id}")
                with en2:
                    ed_terms = st.text_area("Payment Terms", value=target.terms or "", key=f"ed_terms_{target.id}")

                if st.button("Save Invoice Changes", type="primary", use_container_width=True):
                    updated_items: list[InvoiceItemCreate] = []
                    err_msgs: list[str] = []
                    for idx, row in edited_existing_df.iterrows():
                        desc = str(row.get("Description") or "").strip()
                        qty = row.get("Quantity")
                        price = row.get("Unit Price")
                        if not desc and pd.isna(qty) and pd.isna(price):
                            continue
                        try:
                            updated_items.append(
                                InvoiceItemCreate(
                                    description=desc,
                                    quantity=Decimal(str(qty if not pd.isna(qty) else 0)),
                                    unit_price=Decimal(str(price if not pd.isna(price) else 0)),
                                )
                            )
                        except Exception as exc:
                            err_msgs.append(f"Row {idx + 1}: {exc}")

                    if err_msgs:
                        st.error(" | ".join(err_msgs))
                    elif not updated_items:
                        st.error("Invoice must have at least one line item.")
                    else:
                        try:
                            upd_payload = InvoiceUpdate(
                                client_id=ed_client,
                                issue_date=ed_issue,
                                due_date=ed_due,
                                currency=ed_curr,
                                tax_rate=Decimal(str(ed_tax)),
                                discount_amount=Decimal(str(ed_disc)),
                                notes=ed_notes or None,
                                terms=ed_terms or None,
                                items=updated_items,
                            )
                            with get_db() as db:
                                update_invoice(db, user.id, target.id, upd_payload)
                            st.success(f"Updated **{target.invoice_number}** while preserving payment history!")
                            st.rerun()
                        except ValidationError as exc:
                            st.error(format_pydantic_error(exc))
                        except ValueError as exc:
                            st.error(str(exc))
