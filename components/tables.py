"""DataFrame formatting helpers for clean Streamlit tables."""

from __future__ import annotations

from typing import List
import pandas as pd

from backend.models import Invoice, Payment
from utils.formatters import format_currency, humanize_payment_method


def invoices_to_dataframe(invoices: List[Invoice]) -> pd.DataFrame:
    """Convert Invoice ORM instances into a display-ready DataFrame."""
    rows = []
    for inv in invoices:
        client_label = inv.client.name if inv.client else f"Client #{inv.client_id}"
        if inv.client and inv.client.company:
            client_label = f"{inv.client.name} ({inv.client.company})"
        rows.append(
            {
                "ID": inv.id,
                "Invoice #": inv.invoice_number,
                "Client": client_label,
                "Status": inv.status.upper(),
                "Issue Date": inv.issue_date,
                "Due Date": inv.due_date,
                "Total": format_currency(inv.total_amount, inv.currency),
                "Paid": format_currency(inv.amount_paid, inv.currency),
                "Balance Due": format_currency(inv.balance_due, inv.currency),
            }
        )
    return pd.DataFrame(rows)


def payments_to_dataframe(payments: List[Payment]) -> pd.DataFrame:
    """Convert Payment ORM instances into a display-ready DataFrame."""
    rows = []
    for pay in payments:
        inv = pay.invoice
        currency = inv.currency if inv else "USD"
        client_name = inv.client.name if inv and inv.client else "-"
        rows.append(
            {
                "ID": pay.id,
                "Date": pay.payment_date,
                "Invoice #": inv.invoice_number if inv else f"#{pay.invoice_id}",
                "Client": client_name,
                "Method": humanize_payment_method(pay.payment_method),
                "Amount": format_currency(pay.amount, currency),
                "Reference": pay.reference or "-",
                "Notes": pay.notes or "-",
            }
        )
    return pd.DataFrame(rows)
