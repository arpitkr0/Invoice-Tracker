"""KPI card grid rendering component."""

from __future__ import annotations

from html import escape
from typing import Any, Dict, List
import streamlit as st


def render_kpi_row(cards: List[Dict[str, Any]]) -> None:
    """Render a horizontal row of styled SaaS KPI cards.

    Each card dict supports:
    - label: str
    - value: str
    - delta: str (optional)
    - tone: 'positive' | 'warning' | 'danger' | 'neutral' (optional)
    """
    if not cards:
        return
    cols = st.columns(len(cards))
    for col, card in zip(cols, cards):
        label = escape(str(card.get("label", "")))
        value = escape(str(card.get("value", "")))
        delta = escape(str(card.get("delta", "")))
        tone = card.get("tone", "neutral")
        if tone not in {"positive", "warning", "danger", "neutral"}:
            tone = "neutral"

        delta_html = f'<div class="kpi-delta {tone}">{delta}</div>' if delta else ""
        with col:
            st.markdown(
                f"""
                <div class="kpi-card">
                    <div class="kpi-label">{label}</div>
                    <div class="kpi-value">{value}</div>
                    {delta_html}
                </div>
                """,
                unsafe_allow_html=True,
            )
