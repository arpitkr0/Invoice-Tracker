"""Workspace Profile, System Configuration & Account Management Page."""

from __future__ import annotations

import streamlit as st
from pydantic import ValidationError

from backend.auth_service import register_user, update_user_profile
from backend.config import get_settings
from backend.database import get_db
from backend.schemas import UserCreate, UserProfileUpdate
from components.sidebar import bootstrap_app, render_page_header
from utils.seed_data import seed_sample_workspace_data
from utils.validators import format_pydantic_error

user = bootstrap_app(page_title="Settings")
settings = get_settings()

render_page_header(
    "Settings",
    "Configure your business billing details (rendered on PDF invoices), inspect system status, and manage workspace data.",
)

tab_profile, tab_system, tab_accounts = st.tabs(
    ["Business Billing Profile", "System & Data Tools", "User Accounts"]
)

with tab_profile:
    with st.form("profile_form"):
        p1, p2 = st.columns(2)
        with p1:
            full_name = st.text_input("Full Name *", value=user.full_name)
            business_name = st.text_input("Business / Studio Name", value=user.business_name or "")
            business_email = st.text_input("Billing Contact Email", value=user.business_email or "")
            business_phone = st.text_input("Business Phone", value=user.business_phone or "")
        with p2:
            currencies = ["INR", "USD", "EUR", "GBP", "CAD", "AUD"]
            default_currency = st.selectbox(
                "Default Currency",
                currencies,
                index=currencies.index(user.default_currency) if user.default_currency in currencies else 0,
            )
            tax_id = st.text_input("Business Tax ID / GSTIN / PAN", value=user.tax_id or "")
            business_address = st.text_area("Business Address (shown on PDFs)", value=user.business_address or "")

        if st.form_submit_button("Save Profile", type="primary", use_container_width=True):
            try:
                payload = UserProfileUpdate(
                    full_name=full_name,
                    business_name=business_name or None,
                    business_address=business_address or None,
                    business_email=business_email or None,
                    business_phone=business_phone or None,
                    tax_id=tax_id or None,
                    default_currency=default_currency,
                )
                with get_db() as db:
                    update_user_profile(db, user.id, payload)
                st.success("Billing profile updated!")
                st.rerun()
            except ValidationError as exc:
                st.error(format_pydantic_error(exc))
            except ValueError as exc:
                st.error(str(exc))

with tab_system:
    st.markdown("##### Environment & Integration Status")
    s1, s2, s3 = st.columns(3)
    s1.metric("Database Backend", "SQLite + SQLAlchemy")
    s2.metric("Gemini AI Status", "Configured" if settings.is_ai_configured else "Not Configured")
    s3.metric("Auth Gate Mode", "Required" if settings.auth_required else "Single Workspace")

    st.caption(
        f"Active Gemini model: `{settings.gemini_model}`. "
        "Secrets are loaded strictly from environment variables (`.env`) and are never exposed in the UI."
    )

    st.markdown("---")
    st.markdown("##### Sample Workspace Data")
    st.write(
        "Populate sample clients, invoices, and payments into SQLite (only works if your workspace currently has no clients)."
    )
    if st.button("Seed Sample Workspace Data"):
        with get_db() as db:
            res = seed_sample_workspace_data(db, user.id)
        if res["seeded"]:
            st.success(res["message"])
            st.rerun()
        else:
            st.info(res["message"])

with tab_accounts:
    st.write(f"Currently signed in as **{user.full_name}** (`{user.email}`).")
    st.caption(
        "Each user account has strictly isolated clients, invoices, payments, and AI logs in SQLite. "
        "Set `AUTH_REQUIRED=true` in `.env` to enforce login on startup."
    )
    with st.form("create_additional_user"):
        st.markdown("##### Register New Isolated Workspace User")
        nu_name = st.text_input("Full Name")
        nu_biz = st.text_input("Business Name")
        nu_email = st.text_input("Email")
        nu_pass = st.text_input("Password (min 6 chars)", type="password")
        nu_curr = st.selectbox("Currency", ["INR", "USD", "EUR", "GBP", "CAD", "AUD"])
        if st.form_submit_button("Create & Switch to New User"):
            try:
                payload = UserCreate(
                    email=nu_email,
                    full_name=nu_name,
                    password=nu_pass,
                    business_name=nu_biz or None,
                    default_currency=nu_curr,
                )
                with get_db() as db:
                    new_u = register_user(db, payload)
                st.session_state["user_id"] = new_u.id
                st.session_state.pop("ai_chat_history", None)
                st.success(f"Switched workspace to {new_u.full_name}!")
                st.rerun()
            except ValidationError as exc:
                st.error(format_pydantic_error(exc))
            except ValueError as exc:
                st.error(str(exc))
