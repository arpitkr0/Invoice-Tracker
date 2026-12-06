"""Payments Recording & Reconciliation Ledger Page."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
import streamlit as st
from pydantic import ValidationError

from backend.client_service import list_clients
from backend.database import get_db
from backend.invoice_service import get_invoice, list_invoices
from backend.payment_service import delete_payment, list_payments, record_payment
from backend.schemas import PaymentCreate, PaymentMethod
from components.sidebar import bootstrap_app, render_page_header
from components.tables import payments_to_dataframe
from utils.formatters import format_currency, humanize_payment_method
from utils.validators import format_pydantic_error

user = bootstrap_app(page_title="Payments")

render_page_header(
    "Payments",
    "Record full or multiple partial payments, auto-update invoice statuses, and audit payment history.",
)

PAYMENT_METHOD_CHOICES = [
    PaymentMethod.CASH,
    PaymentMethod.UPI,
    PaymentMethod.BANK_TRANSFER,
    PaymentMethod.CARD,
    PaymentMethod.OTHER,
]

tab_record, tab_ledger = st.tabs(["Record Payment", "Payment Ledger"])

with tab_record:
    with get_db() as db:
        all_invoices = list_invoices(db, user.id)
    open_invoices = [
        inv
        for inv in all_invoices
        if inv.status in {"unpaid", "partial", "overdue", "draft"}
        and inv.balance_due > Decimal("0.00")
    ]

    if not open_invoices:
        st.success("All active invoices are paid in full! No pending balances to collect.")
    else:
        inv_map = {
            inv.id: (
                f"{inv.invoice_number} — {inv.client.name if inv.client else 'Client'} "
                f"(Balance: {format_currency(inv.balance_due, inv.currency)} • {inv.status.upper()})"
            )
            for inv in open_invoices
        }
        inv_ids = list(inv_map.keys())
        preselected = st.session_state.pop("preselected_payment_invoice_id", None)
        default_idx = inv_ids.index(preselected) if preselected in inv_ids else 0

        selected_inv_id = st.selectbox(
            "Select Open Invoice *",
            options=inv_ids,
            index=default_idx,
            format_func=lambda iid: inv_map[iid],
        )
        with get_db() as db:
            selected_inv = get_invoice(db, user.id, selected_inv_id)

        if selected_inv is not None:
            max_balance = float(selected_inv.balance_due)

            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Invoice Total", format_currency(selected_inv.total_amount, selected_inv.currency))
            m2.metric("Already Received", format_currency(selected_inv.amount_paid, selected_inv.currency))
            m3.metric("Outstanding Balance", format_currency(selected_inv.balance_due, selected_inv.currency))
            m4.metric("Current Status", selected_inv.status.upper())

            with st.form(f"record_payment_form_{selected_inv.id}"):
                p1, p2, p3 = st.columns(3)
                with p1:
                    pay_amount = st.number_input(
                        f"Payment Amount ({selected_inv.currency}) *",
                        min_value=0.01,
                        max_value=max_balance,
                        value=max_balance,
                        step=100.0,
                    )
                with p2:
                    pay_date = st.date_input("Payment Date *", value=date.today())
                with p3:
                    method = st.selectbox(
                        "Payment Method *",
                        options=PAYMENT_METHOD_CHOICES,
                        format_func=lambda m: humanize_payment_method(m.value),
                    )

                ref = st.text_input("Transaction Reference", placeholder="UTR / NEFT-88412 / Card Auth / Receipt #")
                notes = st.text_area("Notes", placeholder="Optional payment or partial installment note")

                if st.form_submit_button("Record Payment", type="primary", use_container_width=True):
                    try:
                        payload = PaymentCreate(
                            invoice_id=selected_inv.id,
                            amount=Decimal(str(pay_amount)),
                            payment_date=pay_date,
                            payment_method=method,
                            reference=ref or None,
                            notes=notes or None,
                        )
                        with get_db() as db:
                            record_payment(db, user.id, payload)
                        st.success(
                            f"Recorded payment of {format_currency(pay_amount, selected_inv.currency)} for {selected_inv.invoice_number}!"
                        )
                        st.rerun()
                    except ValidationError as exc:
                        st.error(format_pydantic_error(exc))
                    except ValueError as exc:
                        st.error(str(exc))

            if selected_inv.payments:
                st.markdown("##### Previous Payments for This Invoice")
                st.dataframe(
                    payments_to_dataframe(selected_inv.payments),
                    use_container_width=True,
                    hide_index=True,
                )

with tab_ledger:
    with get_db() as db:
        clients = list_clients(db, user.id)
        invoices_all = list_invoices(db, user.id)

    f1, f2 = st.columns(2)
    with f1:
        client_filter_opts = {0: "All Clients"} | {c.id: c.name for c in clients}
        filter_cid = st.selectbox(
            "Filter by Client",
            options=list(client_filter_opts.keys()),
            format_func=lambda cid: client_filter_opts[cid],
            key="payment_ledger_client_filter",
        )
    with f2:
        inv_filter_opts = {0: "All Invoices"} | {
            inv.id: f"{inv.invoice_number} ({inv.client.name if inv.client else 'Client'})"
            for inv in invoices_all
        }
        filter_iid = st.selectbox(
            "Filter by Invoice",
            options=list(inv_filter_opts.keys()),
            format_func=lambda iid: inv_filter_opts[iid],
            key="payment_ledger_invoice_filter",
        )

    with get_db() as db:
        payments = list_payments(
            db,
            user.id,
            invoice_id=filter_iid if filter_iid != 0 else None,
            client_id=filter_cid if filter_cid != 0 else None,
        )

    if not payments:
        st.info("No payments recorded yet.")
    else:
        df = payments_to_dataframe(payments)
        st.dataframe(df, use_container_width=True, hide_index=True)

        st.markdown("---")
        st.subheader("Explicit Payment Reversal (Audit Protected)")
        st.warning(
            "Payment records are never deleted silently. Reversing a payment permanently removes the transaction "
            "and recalculates the parent invoice's received amount and status."
        )
        pay_map = {
            p.id: (
                f"Payment #{p.id} — {p.invoice.invoice_number if p.invoice else ''} • "
                f"{format_currency(p.amount, p.invoice.currency if p.invoice else 'INR')} • "
                f"{humanize_payment_method(p.payment_method)} on {p.payment_date}"
            )
            for p in payments
        }
        del_pay_id = st.selectbox(
            "Select Payment to Reverse",
            options=list(pay_map.keys()),
            format_func=lambda pid: pay_map[pid],
        )
        confirm_rev = st.checkbox(
            "I confirm reversing this payment record and updating the invoice balance"
        )
        if st.button("Reverse Selected Payment", disabled=not confirm_rev):
            try:
                with get_db() as db:
                    delete_payment(db, user.id, del_pay_id)
                st.success("Payment reversed and invoice balance updated.")
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
