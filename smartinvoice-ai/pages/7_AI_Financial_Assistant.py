"""Google Gemini AI Financial Assistant, NL Invoice Creator, Insights, Reminders & Explainer."""

from __future__ import annotations

from decimal import Decimal
import pandas as pd
import streamlit as st
from pydantic import ValidationError

from backend.ai_service import (
    ask_financial_assistant_detailed,
    explain_invoice,
    extract_invoice_from_natural_language,
    generate_business_insights,
    generate_payment_reminder,
    list_recent_ai_logs,
)
from backend.client_service import create_client, list_clients
from backend.config import get_settings
from backend.database import get_db
from backend.invoice_service import compute_invoice_totals, create_invoice, list_invoices
from backend.schemas import ClientCreate, InvoiceCreate, InvoiceItemCreate, InvoiceStatus
from components.sidebar import bootstrap_app, render_page_header
from utils.formatters import format_currency, format_date
from utils.validators import format_pydantic_error

user = bootstrap_app(page_title="AI Financial Assistant")
settings = get_settings()
currency = user.default_currency or "INR"

render_page_header(
    "AI Financial Assistant",
    "Controlled Gemini AI assistant grounded in your live SQLite data, with natural-language invoicing, monthly insights, reminders, and invoice explanations.",
)

if not settings.is_ai_configured:
    st.info(
        "Gemini API key is not configured in `.env`. SmartInvoice AI will run in **deterministic fallback mode** using your live SQLite data until you add `GEMINI_API_KEY`."
    )

tab_chat, tab_nl_inv, tab_insights, tab_reminders, tab_explain, tab_logs = st.tabs(
    [
        "💬 Financial Assistant",
        "🪄 NL Invoice Creator",
        "📊 Monthly Business Insights",
        "✉️ Payment Reminders",
        "🔍 Invoice Explainer",
        "📜 Activity Log",
    ]
)

# ---------------------------------------------------------------------------
# TAB 1: FEATURE 1 - CONTROLLED FUNCTION-CALLING AI ASSISTANT
# ---------------------------------------------------------------------------
with tab_chat:
    if "ai_chat_history" not in st.session_state:
        st.session_state["ai_chat_history"] = []

    st.caption("Quick financial questions (grounded in your live SQLite records):")
    row1_q = [
        "How much did I earn this month?",
        "How much money is pending?",
        "Which clients haven't paid?",
        "Which invoices are overdue?",
    ]
    row2_q = [
        "Compare this month's revenue with last month.",
        "Who are my highest-paying clients?",
        "What is my average invoice value?",
    ]

    queued_prompt = None
    cols_r1 = st.columns(4)
    for idx, q_text in enumerate(row1_q):
        with cols_r1[idx]:
            if st.button(q_text, key=f"quick_q1_{idx}", use_container_width=True):
                queued_prompt = q_text

    cols_r2 = st.columns(3)
    for idx, q_text in enumerate(row2_q):
        with cols_r2[idx]:
            if st.button(q_text, key=f"quick_q2_{idx}", use_container_width=True):
                queued_prompt = q_text

    for msg in st.session_state["ai_chat_history"]:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("tools_called"):
                st.caption(f"Verified tools used: `{', '.join(msg['tools_called'])}`")

    user_input = st.chat_input(
        "Ask about earnings, pending payments, overdue invoices, month-over-month revenue, or top clients..."
    )
    prompt_to_run = queued_prompt or user_input

    if prompt_to_run:
        st.session_state["ai_chat_history"].append({"role": "user", "content": prompt_to_run})
        with st.chat_message("user"):
            st.markdown(prompt_to_run)

        with st.chat_message("assistant"):
            with st.spinner("Retrieving verified database metrics..."):
                try:
                    with get_db() as db:
                        res = ask_financial_assistant_detailed(
                            db,
                            user.id,
                            prompt_to_run,
                            chat_history=st.session_state["ai_chat_history"][:-1],
                            allow_fallback=True,
                            currency=currency,
                        )
                    if res["source"] == "fallback":
                        st.warning(f"Using verified local fallback ({res['fallback_reason']})")
                    st.markdown(res["answer"])
                    if res["tools_called"]:
                        st.caption(f"Verified tools used: `{', '.join(res['tools_called'])}`")
                    st.session_state["ai_chat_history"].append(
                        {
                            "role": "assistant",
                            "content": res["answer"],
                            "tools_called": res["tools_called"],
                        }
                    )
                except Exception as exc:
                    st.error(f"Assistant error: {exc}")

    if st.session_state["ai_chat_history"]:
        if st.button("Clear Chat History"):
            st.session_state["ai_chat_history"] = []
            st.rerun()

# ---------------------------------------------------------------------------
# TAB 2: FEATURE 2 - NATURAL LANGUAGE INVOICE CREATION (PREVIEW + CONFIRM)
# ---------------------------------------------------------------------------
with tab_nl_inv:
    st.write(
        "Describe an invoice in ordinary language. SmartInvoice AI extracts the structured fields, "
        "calculates totals deterministically in Python, and asks for your confirmation before saving."
    )
    nl_input = st.text_area(
        "Describe your invoice",
        placeholder="Create an invoice for Rahul Sharma for website development worth Rs. 15000, due in 15 days.",
        height=100,
        key="nl_invoice_prompt",
    )

    if st.button("✨ Extract & Preview Invoice", type="primary"):
        if not nl_input.strip():
            st.error("Please enter an invoice description first.")
        else:
            with st.spinner("Extracting invoice details and validating schema..."):
                try:
                    with get_db() as db:
                        preview = extract_invoice_from_natural_language(
                            db,
                            user.id,
                            nl_input,
                            default_currency=currency,
                            allow_fallback=True,
                        )
                    st.session_state["nl_invoice_preview"] = preview
                except Exception as exc:
                    st.error(f"Could not extract invoice: {exc}")

    preview = st.session_state.get("nl_invoice_preview")
    if preview:
        st.markdown("---")
        st.subheader("Invoice Preview — Review & Confirm Before Saving")
        if preview["source"] == "fallback":
            st.warning(
                f"Extracted via deterministic fallback parser ({preview['fallback_reason']}). "
                "Please verify fields below before confirming."
            )

        ext = preview["extraction"]
        with get_db() as db:
            existing_clients = list_clients(db, user.id)

        client_mode_options = ["Use Existing Client", "Create New Client"]
        matched = preview["matched_client"]
        default_mode_idx = 0 if matched is not None else (1 if not existing_clients else 1)

        mode = st.radio(
            "Client Assignment",
            options=client_mode_options,
            index=default_mode_idx,
            horizontal=True,
            key="nl_client_mode",
        )

        selected_client_id = None
        new_client_name = ext.client_name
        new_client_email = ""
        if mode == "Use Existing Client" and existing_clients:
            c_map = {
                c.id: f"{c.name} ({c.company})" if c.company else c.name for c in existing_clients
            }
            c_ids = list(c_map.keys())
            default_c_idx = c_ids.index(matched.id) if matched and matched.id in c_ids else 0
            selected_client_id = st.selectbox(
                "Select Client",
                options=c_ids,
                index=default_c_idx,
                format_func=lambda cid: c_map[cid],
                key="nl_existing_client_sel",
            )
        else:
            nc1, nc2 = st.columns(2)
            with nc1:
                new_client_name = st.text_input("New Client Name *", value=ext.client_name, key="nl_new_cname")
            with nc2:
                suggested_email = (
                    re_email
                    if (
                        re_email := "".join(
                            ch for ch in ext.client_name.lower() if ch.isalnum()
                        )
                    )
                    else "client"
                )
                new_client_email = st.text_input(
                    "Client Email *",
                    value=f"{suggested_email}@example.com",
                    key="nl_new_cemail",
                )

        p_col1, p_col2, p_col3, p_col4, p_col5 = st.columns(5)
        currencies = ["INR", "USD", "EUR", "GBP", "CAD", "AUD"]
        with p_col1:
            pv_issue = st.date_input("Issue Date", value=preview["issue_date"], key="nl_pv_issue")
        with p_col2:
            pv_due = st.date_input("Due Date", value=preview["due_date"], key="nl_pv_due")
        with p_col3:
            pv_curr = st.selectbox(
                "Currency",
                currencies,
                index=currencies.index(ext.currency) if ext.currency in currencies else 0,
                key="nl_pv_curr",
            )
        with p_col4:
            pv_tax = st.number_input(
                "Tax (%)",
                min_value=0.0,
                max_value=100.0,
                value=float(ext.tax_rate),
                step=0.5,
                key="nl_pv_tax",
            )
        with p_col5:
            pv_disc = st.number_input(
                "Discount",
                min_value=0.0,
                value=float(ext.discount_amount),
                step=100.0,
                key="nl_pv_disc",
            )

        pv_items_df = pd.DataFrame(
            [
                {
                    "Description": it.description,
                    "Quantity": float(it.quantity),
                    "Unit Price": float(it.unit_price),
                }
                for it in ext.items
            ]
        )
        edited_pv_df = st.data_editor(
            pv_items_df,
            num_rows="dynamic",
            use_container_width=True,
            column_config={
                "Description": st.column_config.TextColumn("Description", required=True, width="large"),
                "Quantity": st.column_config.NumberColumn("Quantity", min_value=0.01, step=1.0, required=True),
                "Unit Price": st.column_config.NumberColumn("Unit Price", min_value=0.0, step=100.0, required=True),
            },
            key="nl_pv_items",
        )

        # Deterministic backend preview totals
        pv_items: list[InvoiceItemCreate] = []
        pv_errs: list[str] = []
        for idx, row in edited_pv_df.iterrows():
            desc = str(row.get("Description") or "").strip()
            qty = row.get("Quantity")
            price = row.get("Unit Price")
            if not desc and pd.isna(qty) and pd.isna(price):
                continue
            try:
                pv_items.append(
                    InvoiceItemCreate(
                        description=desc,
                        quantity=Decimal(str(qty if not pd.isna(qty) else 0)),
                        unit_price=Decimal(str(price if not pd.isna(price) else 0)),
                    )
                )
            except Exception as exc:
                pv_errs.append(f"Row {idx + 1}: {exc}")

        if pv_items and not pv_errs:
            try:
                sub, tax_a, disc_a, tot_a, _ = compute_invoice_totals(
                    pv_items, Decimal(str(pv_tax)), Decimal(str(pv_disc))
                )
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Subtotal", format_currency(sub, pv_curr))
                m2.metric("Discount", format_currency(disc_a, pv_curr))
                m3.metric(f"Tax ({pv_tax:g}%)", format_currency(tax_a, pv_curr))
                m4.metric("Grand Total", format_currency(tot_a, pv_curr))
            except ValueError as exc:
                st.warning(str(exc))

        pv_notes = st.text_input("Notes", value=ext.notes or "", key="nl_pv_notes")
        pv_terms = st.text_input("Payment Terms", value=ext.terms or "", key="nl_pv_terms")

        c_btn1, c_btn2 = st.columns([2, 1])
        with c_btn1:
            if st.button("✅ Confirm & Save Invoice to SQLite", type="primary", use_container_width=True):
                if pv_errs:
                    st.error(" | ".join(pv_errs))
                elif not pv_items:
                    st.error("At least one line item is required.")
                else:
                    try:
                        with get_db() as db:
                            target_cid = selected_client_id
                            if target_cid is None:
                                created_client = create_client(
                                    db,
                                    user.id,
                                    ClientCreate(
                                        name=new_client_name,
                                        email=new_client_email,
                                    ),
                                )
                                target_cid = created_client.id

                            inv_payload = InvoiceCreate(
                                client_id=target_cid,
                                issue_date=pv_issue,
                                due_date=pv_due,
                                currency=pv_curr,
                                tax_rate=Decimal(str(pv_tax)),
                                discount_amount=Decimal(str(pv_disc)),
                                status=InvoiceStatus.UNPAID,
                                notes=pv_notes or None,
                                terms=pv_terms or None,
                                items=pv_items,
                            )
                            saved_inv = create_invoice(db, user.id, inv_payload)
                        st.session_state.pop("nl_invoice_preview", None)
                        st.success(f"Invoice **{saved_inv.invoice_number}** saved to SQLite!")
                    except ValidationError as exc:
                        st.error(format_pydantic_error(exc))
                    except ValueError as exc:
                        st.error(str(exc))
        with c_btn2:
            if st.button("Discard Preview", use_container_width=True):
                st.session_state.pop("nl_invoice_preview", None)
                st.rerun()

# ---------------------------------------------------------------------------
# TAB 3: FEATURE 3 - AI BUSINESS INSIGHTS
# ---------------------------------------------------------------------------
with tab_insights:
    st.write(
        "Generate an executive monthly summary comparing current vs. previous month revenue, "
        "collection performance, outstanding balances, overdue trends, and client concentration."
    )
    if st.button("✨ Generate Monthly Business Insights", type="primary"):
        with st.spinner("Analyzing monthly SQLite performance metrics..."):
            try:
                with get_db() as db:
                    ins = generate_business_insights(
                        db, user.id, allow_fallback=True, currency=currency
                    )
                st.session_state["latest_ai_insights"] = ins
            except Exception as exc:
                st.error(f"Unable to generate insights: {exc}")

    latest = st.session_state.get("latest_ai_insights")
    if latest:
        mom = latest["data"]["month_over_month_comparison"]
        cur = mom["current_month"]
        prev = mom["previous_month"]
        k1, k2, k3 = st.columns(3)
        k1.metric(
            f"{cur['month_label']} Billed",
            format_currency(cur["billed_revenue"], currency),
            delta=format_currency(mom["billed_revenue_change"], currency) + f" vs {prev['month_label']}",
        )
        k2.metric(
            f"{cur['month_label']} Collected",
            format_currency(cur["earnings_received"], currency),
            delta=format_currency(mom["earnings_received_change"], currency) + f" vs {prev['month_label']}",
        )
        k3.metric(
            "Overdue Balance",
            format_currency(latest["data"]["outstanding_and_overdue"]["overdue_amount"], currency),
            delta=f"{latest['data']['outstanding_and_overdue']['overdue_count']} overdue invoice(s)",
            delta_color="inverse",
        )

        if latest["source"] == "fallback":
            st.warning(f"Generated via local verified summary ({latest['fallback_reason']}).")
        st.markdown(
            f'<div class="insight-card"><strong>Engine:</strong> {latest["model"]} &nbsp;|&nbsp; '
            f'<strong>Data As Of:</strong> {latest["data"]["as_of_date"]}</div>',
            unsafe_allow_html=True,
        )
        st.markdown(latest["insights_markdown"])

# ---------------------------------------------------------------------------
# TAB 4: FEATURE 4 - AI PAYMENT REMINDER GENERATOR
# ---------------------------------------------------------------------------
with tab_reminders:
    with get_db() as db:
        all_invs = list_invoices(db, user.id)
    remindable = [inv for inv in all_invs if inv.status in {"overdue", "unpaid", "partial"}]

    if not remindable:
        st.success("No unpaid, partial, or overdue invoices require reminders.")
    else:
        rem_map = {
            inv.id: (
                f"{inv.invoice_number} — {inv.client.name if inv.client else 'Client'} "
                f"(Balance: {format_currency(inv.balance_due, inv.currency)} • Due {format_date(inv.due_date)} • {inv.status.upper()})"
            )
            for inv in remindable
        }
        r1, r2 = st.columns([2, 1])
        with r1:
            rem_inv_id = st.selectbox(
                "Select Invoice",
                options=list(rem_map.keys()),
                format_func=lambda iid: rem_map[iid],
            )
        with r2:
            tone = st.selectbox("Tone", ["Friendly", "Professional", "Firm"])

        if st.button("✉️ Generate Payment Reminder", type="primary"):
            with st.spinner("Drafting tailored payment reminder..."):
                try:
                    with get_db() as db:
                        rem = generate_payment_reminder(
                            db, user.id, rem_inv_id, tone=tone, allow_fallback=True
                        )
                    st.session_state["latest_reminder_result"] = rem
                except Exception as exc:
                    st.error(f"Failed to generate reminder: {exc}")

        rem_res = st.session_state.get("latest_reminder_result")
        if rem_res:
            meta = rem_res["metadata"]
            if rem_res["source"] == "fallback":
                st.warning(f"Drafted using local verified template ({rem_res['fallback_reason']}).")
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Client", meta["client_name"])
            m2.metric("Invoice #", meta["invoice_number"])
            m3.metric("Outstanding", format_currency(meta["balance_due"], meta["currency"]))
            m4.metric("Days Overdue", str(meta["days_overdue"]))

            st.markdown("##### Ready-to-Copy Email (click copy icon in top-right)")
            st.code(rem_res["formatted_email"], language=None)
            st.text_area(
                "Edit before sending (optional)",
                value=rem_res["formatted_email"],
                height=220,
                key="reminder_edit_box",
            )

# ---------------------------------------------------------------------------
# TAB 5: FEATURE 5 - AI INVOICE EXPLANATION
# ---------------------------------------------------------------------------
with tab_explain:
    with get_db() as db:
        explainable = list_invoices(db, user.id)

    if not explainable:
        st.info("Create an invoice first to inspect and ask questions about its billing breakdown.")
    else:
        exp_map = {
            inv.id: f"{inv.invoice_number} — {inv.client.name if inv.client else 'Client'} ({format_currency(inv.total_amount, inv.currency)})"
            for inv in explainable
        }
        exp_inv_id = st.selectbox(
            "Select Invoice to Explain",
            options=list(exp_map.keys()),
            format_func=lambda iid: exp_map[iid],
            key="explain_inv_select",
        )

        eq1, eq2, eq3 = st.columns(3)
        quick_exp_q = None
        with eq1:
            if st.button("Explain tax & discount math", use_container_width=True):
                quick_exp_q = "Explain the tax and discount calculation on this invoice step by step."
        with eq2:
            if st.button("Explain balance & payments", use_container_width=True):
                quick_exp_q = "Why is the remaining balance due this amount, and what payments were applied?"
        with eq3:
            if st.button("Summarize terms & line items", use_container_width=True):
                quick_exp_q = "Summarize all line items, due date, and payment terms for this invoice."

        custom_exp_q = st.text_input(
            "Or ask your own question about this invoice",
            placeholder="e.g., How was the 18% GST calculated after the discount?",
        )

        if st.button("🔍 Explain Invoice", type="primary") or quick_exp_q:
            q_to_ask = quick_exp_q or custom_exp_q or "Explain the complete billing, tax, and payment breakdown of this invoice."
            with st.spinner("Analyzing verified invoice breakdown..."):
                try:
                    with get_db() as db:
                        exp_res = explain_invoice(
                            db, user.id, exp_inv_id, q_to_ask, allow_fallback=True
                        )
                    st.session_state["latest_invoice_explanation"] = exp_res
                except Exception as exc:
                    st.error(f"Could not explain invoice: {exc}")

        exp_out = st.session_state.get("latest_invoice_explanation")
        if exp_out:
            if exp_out["source"] == "fallback":
                st.warning(f"Showing deterministic breakdown ({exp_out['fallback_reason']}).")
            st.markdown(exp_out["explanation"])

# ---------------------------------------------------------------------------
# TAB 6: AI INTERACTION LOG
# ---------------------------------------------------------------------------
with tab_logs:
    with get_db() as db:
        logs = list_recent_ai_logs(db, user.id, limit=20)
    if not logs:
        st.info("No AI interactions logged yet.")
    else:
        for log in logs:
            with st.expander(f"[{log.interaction_type.upper()}] {log.prompt[:80]} ({log.model_name})"):
                st.caption(f"Timestamp (UTC): {log.created_at}")
                st.markdown(log.response)
