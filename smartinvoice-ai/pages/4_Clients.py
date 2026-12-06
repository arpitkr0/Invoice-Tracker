"""Clients Directory & Billing History Management Page."""

from __future__ import annotations

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from backend.client_service import (
    create_client,
    delete_client,
    get_client_billing_summary,
    list_clients_with_stats,
    update_client,
)
from backend.database import get_db
from backend.schemas import ClientCreate, ClientUpdate
from components.sidebar import bootstrap_app, render_page_header
from components.tables import invoices_to_dataframe, payments_to_dataframe
from utils.formatters import format_currency
from utils.validators import format_pydantic_error

user = bootstrap_app(page_title="Clients")
currency = user.default_currency or "INR"

render_page_header(
    "Clients",
    "Manage customer profiles, GSTIN details, client-specific invoices, and billing balances.",
)

tab_dir, tab_add = st.tabs(["Client Directory & History", "Add New Client"])

with tab_dir:
    search = st.text_input("Search clients by name, company, or email", placeholder="Northstar")
    with get_db() as db:
        client_stats = list_clients_with_stats(db, user.id, search=search)

    if not client_stats:
        st.info("No clients found. Add your first client using the **Add New Client** tab.")
    else:
        display_df = pd.DataFrame(
            [
                {
                    "ID": c["id"],
                    "Name": c["name"],
                    "Company": c["company"],
                    "Email": c["email"],
                    "Phone": c["phone"],
                    "Terms (Days)": c["payment_terms_days"],
                    "Invoices": c["invoice_count"],
                    "Total Billed": format_currency(c["total_billed"], currency),
                    "Received": format_currency(c["total_paid"], currency),
                    "Outstanding": format_currency(c["outstanding_balance"], currency),
                }
                for c in client_stats
            ]
        )
        st.dataframe(display_df, use_container_width=True, hide_index=True)

        st.markdown("---")
        client_map = {
            c["id"]: f"{c['name']} ({c['company']})" if c["company"] != "-" else c["name"]
            for c in client_stats
        }
        selected_cid = st.selectbox(
            "Inspect or Edit Client",
            options=list(client_map.keys()),
            format_func=lambda cid: client_map[cid],
        )

        with get_db() as db:
            summary = get_client_billing_summary(db, user.id, selected_cid)

        c_obj = summary["client"]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Total Invoices", summary["invoice_count"])
        m2.metric("Total Billed", format_currency(summary["total_billed"], currency))
        m3.metric("Total Received", format_currency(summary["total_paid"], currency))
        m4.metric("Outstanding Balance", format_currency(summary["outstanding_balance"], currency))

        hist_col, edit_col = st.columns([1.35, 1])
        with hist_col:
            hist_tab_inv, hist_tab_pay = st.tabs(
                [f"Invoices ({len(summary['invoices'])})", f"Payments ({len(summary['payments'])})"]
            )
            with hist_tab_inv:
                if summary["invoices"]:
                    st.dataframe(
                        invoices_to_dataframe(summary["invoices"]),
                        use_container_width=True,
                        hide_index=True,
                    )
                else:
                    st.caption("No invoices billed to this client yet.")
            with hist_tab_pay:
                if summary["payments"]:
                    st.dataframe(
                        payments_to_dataframe(summary["payments"]),
                        use_container_width=True,
                        hide_index=True,
                    )
                else:
                    st.caption("No payments received from this client yet.")

        with edit_col:
            st.markdown("##### Edit Client Details")
            with st.form(f"edit_client_form_{c_obj.id}"):
                ed_name = st.text_input("Contact Name *", value=c_obj.name)
                ed_company = st.text_input("Company", value=c_obj.company or "")
                ed_email = st.text_input("Email *", value=c_obj.email)
                ed_phone = st.text_input("Phone", value=c_obj.phone or "")
                ed_address = st.text_area("Billing Address", value=c_obj.address or "")
                ed_tax = st.text_input("GSTIN / Tax ID (Optional)", value=c_obj.tax_id or "")
                ed_terms = st.number_input(
                    "Default Payment Terms (days)",
                    min_value=0,
                    max_value=365,
                    value=int(c_obj.payment_terms_days),
                )
                ed_notes = st.text_area("Notes", value=c_obj.notes or "")

                if st.form_submit_button("Save Changes", type="primary", use_container_width=True):
                    try:
                        payload = ClientUpdate(
                            name=ed_name,
                            company=ed_company or None,
                            email=ed_email,
                            phone=ed_phone or None,
                            address=ed_address or None,
                            tax_id=ed_tax or None,
                            payment_terms_days=int(ed_terms),
                            notes=ed_notes or None,
                        )
                        with get_db() as db:
                            update_client(db, user.id, c_obj.id, payload)
                        st.success("Client updated!")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(format_pydantic_error(exc))
                    except ValueError as exc:
                        st.error(str(exc))

            if summary["invoice_count"] > 0:
                st.caption(
                    f"Deletion disabled: this client has {summary['invoice_count']} linked invoice(s)."
                )
            else:
                confirm_del = st.checkbox("Confirm delete client", key=f"del_client_chk_{c_obj.id}")
                if st.button("🗑️ Delete Client", disabled=not confirm_del, use_container_width=True):
                    try:
                        with get_db() as db:
                            delete_client(db, user.id, c_obj.id)
                        st.success("Client deleted.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))

with tab_add:
    with st.form("add_client_form"):
        col1, col2 = st.columns(2)
        with col1:
            name = st.text_input("Contact Name *", placeholder="Aarav Mehta")
            company = st.text_input("Company Name", placeholder="Northstar FinTech Pvt Ltd")
            email = st.text_input("Billing Email *", placeholder="ap@northstarfintech.in")
            phone = st.text_input("Phone", placeholder="+91 98201 44120")
        with col2:
            tax_id = st.text_input("GSTIN (Optional)", placeholder="27AABCU9603R1ZM")
            terms_days = st.number_input("Default Payment Terms (Days)", min_value=0, max_value=365, value=14)
            address = st.text_area("Billing Address", placeholder="Bandra Kurla Complex, Mumbai, MH")
            notes = st.text_area("Internal Notes", placeholder="Preferred billing contact or project notes")

        if st.form_submit_button("Add Client", type="primary", use_container_width=True):
            try:
                payload = ClientCreate(
                    name=name,
                    company=company or None,
                    email=email,
                    phone=phone or None,
                    address=address or None,
                    tax_id=tax_id or None,
                    payment_terms_days=int(terms_days),
                    notes=notes or None,
                )
                with get_db() as db:
                    created = create_client(db, user.id, payload)
                st.success(f"Client **{created.name}** added successfully!")
                st.rerun()
            except ValidationError as exc:
                st.error(format_pydantic_error(exc))
            except ValueError as exc:
                st.error(str(exc))
