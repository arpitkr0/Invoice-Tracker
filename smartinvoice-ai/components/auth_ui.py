"""Sign-in and registration UI when authentication is enabled."""

from __future__ import annotations

import streamlit as st
from pydantic import ValidationError

from backend.auth_service import authenticate_user, register_user
from backend.database import get_db
from backend.schemas import UserCreate, UserLogin
from utils.validators import format_pydantic_error


def render_auth_gate() -> None:
    """Render a centered SaaS authentication card."""
    _, center, _ = st.columns([1, 1.5, 1])
    with center:
        st.markdown(
            """
            <div class="page-header" style="text-align:center; margin-top:2rem;">
                <div class="page-header-title">SmartInvoice AI</div>
                <p class="page-header-subtitle">Intelligent Invoice Management &amp; Financial Analytics</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        tab_login, tab_register = st.tabs(["Sign In", "Create Workspace Account"])

        with tab_login:
            with st.form("login_form"):
                email = st.text_input("Email Address", placeholder="you@company.com")
                password = st.text_input("Password", type="password")
                submitted = st.form_submit_button("Sign In", type="primary", use_container_width=True)
                if submitted:
                    try:
                        payload = UserLogin(email=email, password=password)
                        with get_db() as db:
                            user = authenticate_user(db, payload)
                        if user is None:
                            st.error("Invalid email or password.")
                        else:
                            st.session_state["user_id"] = user.id
                            st.rerun()
                    except ValidationError as exc:
                        st.error(format_pydantic_error(exc))

        with tab_register:
            with st.form("register_form"):
                full_name = st.text_input("Full Name", placeholder="Jordan Taylor")
                business_name = st.text_input("Business / Studio Name", placeholder="Taylor Digital LLC")
                reg_email = st.text_input("Work Email", placeholder="jordan@taylordigital.io")
                currency = st.selectbox("Default Currency", ["INR", "USD", "EUR", "GBP", "CAD", "AUD"])
                reg_password = st.text_input("Password (min 6 chars)", type="password")
                reg_submitted = st.form_submit_button("Create Account", type="primary", use_container_width=True)
                if reg_submitted:
                    try:
                        payload = UserCreate(
                            email=reg_email,
                            full_name=full_name,
                            password=reg_password,
                            business_name=business_name or None,
                            default_currency=currency,
                        )
                        with get_db() as db:
                            user = register_user(db, payload)
                        st.session_state["user_id"] = user.id
                        st.success("Account created! Loading your workspace...")
                        st.rerun()
                    except ValidationError as exc:
                        st.error(format_pydantic_error(exc))
                    except ValueError as exc:
                        st.error(str(exc))
