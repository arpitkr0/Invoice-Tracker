"""Shared layout bootstrap, CSS injection, sidebar navigation, and user session guard."""

from __future__ import annotations

from pathlib import Path
import streamlit as st

from backend.auth_service import get_or_create_default_user, get_user_by_id
from backend.config import BASE_DIR, get_settings
from backend.database import get_db, init_db
from backend.models import User
from components.auth_ui import render_auth_gate


def inject_global_styles() -> None:
    """Load and inject custom SaaS CSS stylesheet."""
    css_path = Path(BASE_DIR) / "assets" / "styles.css"
    if css_path.exists():
        css = css_path.read_text(encoding="utf-8")
        st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def render_page_header(title: str, subtitle: str) -> None:
    """Render a consistent top header card on each page."""
    st.markdown(
        f"""
        <div class="page-header">
            <div class="page-header-title">{title}</div>
            <p class="page-header-subtitle">{subtitle}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )


def bootstrap_app(page_title: str = "Dashboard") -> User:
    """Initialize page config, CSS, DB, user isolation session, and sidebar."""
    st.set_page_config(
        page_title=f"{page_title} | SmartInvoice AI",
        page_icon="💼",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_global_styles()
    init_db()

    settings = get_settings()
    user: User | None = None
    session_user_id = st.session_state.get("user_id")

    with get_db() as db:
        if session_user_id is not None:
            user = get_user_by_id(db, int(session_user_id))
            if user is None:
                st.session_state.pop("user_id", None)

        if user is None and not settings.auth_required:
            user = get_or_create_default_user(db)
            st.session_state["user_id"] = user.id

    if user is None:
        render_auth_gate()
        st.stop()

    render_sidebar(user)
    return user


def render_sidebar(user: User) -> None:
    """Render the 8-page SaaS navigation sidebar."""
    settings = get_settings()
    with st.sidebar:
        st.markdown(
            """
            <div class="sidebar-brand">
                <div class="sidebar-brand-title">SmartInvoice AI</div>
                <div class="sidebar-brand-sub">Intelligent Billing &amp; Analytics</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.page_link("app.py", label="Dashboard", icon="📊")
        st.page_link("pages/2_Invoices.py", label="Invoices", icon="🧾")
        st.page_link("pages/3_Create_Invoice.py", label="Create Invoice", icon="➕")
        st.page_link("pages/4_Clients.py", label="Clients", icon="👥")
        st.page_link("pages/5_Payments.py", label="Payments", icon="💳")
        st.page_link("pages/6_Earnings_and_Analytics.py", label="Earnings & Analytics", icon="📈")
        st.page_link("pages/7_AI_Financial_Assistant.py", label="AI Financial Assistant", icon="✨")
        st.page_link("pages/8_Settings.py", label="Settings", icon="⚙️")

        st.divider()
        workspace_label = user.business_name or user.full_name
        st.caption(f"Workspace: **{workspace_label}**")
        st.caption(f"Currency: **{user.default_currency}**")

        if settings.is_ai_configured:
            st.caption("Gemini AI: **Connected**")
        else:
            st.caption("Gemini AI: **API key needed (.env)**")

        if settings.auth_required:
            if st.button("Sign Out", use_container_width=True):
                st.session_state.pop("user_id", None)
                st.session_state.pop("ai_chat_history", None)
                st.rerun()
