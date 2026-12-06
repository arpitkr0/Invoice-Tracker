"""Professional PDF invoice generation using ReportLab."""

from __future__ import annotations

import io
from decimal import Decimal
from typing import Optional
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from backend.models import Invoice, User

NAVY = colors.HexColor("#0F172A")
BLUE_ACCENT = colors.HexColor("#1E3A8A")
SUBTLE_BLUE_BG = colors.HexColor("#EFF6FF")
SLATE_TEXT = colors.HexColor("#334155")
MUTED_TEXT = colors.HexColor("#64748B")
BORDER_GRAY = colors.HexColor("#CBD5E1")
ROW_ALT_BG = colors.HexColor("#F8FAFC")


def _fmt_money(amount: Decimal | float, currency: str) -> str:
    return f"{currency.upper()} {float(amount):,.2f}"


def _esc_multiline(text: str) -> str:
    return escape(text).replace("\n", "<br/>")


def generate_invoice_pdf(invoice: Invoice, issuer: Optional[User] = None) -> bytes:
    """Render an Invoice ORM object (with client, items, and payments loaded) into PDF bytes."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Invoice {invoice.invoice_number}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "InvoiceTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=22,
        textColor=NAVY,
        spaceAfter=4,
    )
    brand_style = ParagraphStyle(
        "BrandName",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=14,
        textColor=BLUE_ACCENT,
        spaceAfter=2,
    )
    normal_style = ParagraphStyle(
        "BodyText",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13.5,
        textColor=SLATE_TEXT,
    )
    muted_style = ParagraphStyle(
        "MutedText",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=MUTED_TEXT,
    )
    section_label = ParagraphStyle(
        "SectionLabel",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=8.5,
        textColor=BLUE_ACCENT,
        spaceAfter=3,
    )

    story = []

    raw_issuer_name = (
        (issuer.business_name or issuer.full_name)
        if issuer is not None
        else "SmartInvoice AI Workspace"
    )
    issuer_name = escape(raw_issuer_name)
    issuer_lines = [f"<b>{issuer_name}</b>"]
    if issuer is not None:
        if issuer.business_address:
            issuer_lines.append(_esc_multiline(issuer.business_address))
        contact_email = issuer.business_email or issuer.email
        if contact_email:
            issuer_lines.append(f"Email: {escape(contact_email)}")
        if issuer.business_phone:
            issuer_lines.append(f"Phone: {escape(issuer.business_phone)}")
        if issuer.tax_id:
            issuer_lines.append(f"Tax ID: {escape(issuer.tax_id)}")

    status_label = escape(invoice.status.upper())
    meta_html = (
        f"<b>Invoice #:</b> {escape(invoice.invoice_number)}<br/>"
        f"<b>Payment Status:</b> {status_label}<br/>"
        f"<b>Issue Date:</b> {invoice.issue_date.strftime('%b %d, %Y')}<br/>"
        f"<b>Due Date:</b> {invoice.due_date.strftime('%b %d, %Y')}<br/>"
        f"<b>Currency:</b> {escape(invoice.currency.upper())}"
    )

    header_table = Table(
        [
            [
                Paragraph(issuer_name, brand_style),
                Paragraph("INVOICE", title_style),
            ],
            [
                Paragraph("<br/>".join(issuer_lines[1:]) or "&nbsp;", muted_style),
                Paragraph(meta_html, normal_style),
            ],
        ],
        colWidths=[100 * mm, 74 * mm],
    )
    header_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (1, 0), (1, 1), "RIGHT"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LINEBELOW", (0, 1), (-1, 1), 1.2, BLUE_ACCENT),
            ]
        )
    )
    story.append(header_table)
    story.append(Spacer(1, 8 * mm))

    # Bill To block
    client = invoice.client
    bill_to_lines = []
    if client is not None:
        bill_to_lines.append(f"<b>{escape(client.name)}</b>")
        if client.company:
            bill_to_lines.append(escape(client.company))
        if client.address:
            bill_to_lines.append(_esc_multiline(client.address))
        bill_to_lines.append(escape(client.email))
        if client.phone:
            bill_to_lines.append(escape(client.phone))
        if client.tax_id:
            bill_to_lines.append(f"Tax ID: {escape(client.tax_id)}")
    else:
        bill_to_lines.append("Client details unavailable")

    summary_box = (
        f"<b>Total Amount:</b> {_fmt_money(invoice.total_amount, invoice.currency)}<br/>"
        f"<b>Amount Paid:</b> {_fmt_money(invoice.amount_paid, invoice.currency)}<br/>"
        f"<b>Balance Due:</b> {_fmt_money(invoice.balance_due, invoice.currency)}"
    )

    bill_table = Table(
        [
            [
                Paragraph("BILL TO", section_label),
                Paragraph("PAYMENT SUMMARY", section_label),
            ],
            [
                Paragraph("<br/>".join(bill_to_lines), normal_style),
                Paragraph(summary_box, normal_style),
            ],
        ],
        colWidths=[100 * mm, 74 * mm],
    )
    bill_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (1, 0), (1, 1), SUBTLE_BLUE_BG),
                ("BOX", (1, 0), (1, 1), 0.5, BORDER_GRAY),
                ("LEFTPADDING", (1, 0), (1, 1), 8),
                ("RIGHTPADDING", (1, 0), (1, 1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(bill_table)
    story.append(Spacer(1, 8 * mm))

    # Itemized billing table
    item_rows = [["#", "Description", "Qty", "Unit Price", "Line Total"]]
    for idx, item in enumerate(invoice.items, start=1):
        item_rows.append(
            [
                str(idx),
                Paragraph(escape(item.description), normal_style),
                f"{float(item.quantity):g}",
                _fmt_money(item.unit_price, invoice.currency),
                _fmt_money(item.line_total, invoice.currency),
            ]
        )

    items_table = Table(
        item_rows,
        colWidths=[10 * mm, 88 * mm, 18 * mm, 29 * mm, 29 * mm],
        repeatRows=1,
    )
    table_style_cmds = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 9),
        ("ALIGN", (0, 0), (0, -1), "CENTER"),
        ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, BORDER_GRAY),
    ]
    for row_idx in range(1, len(item_rows)):
        if row_idx % 2 == 0:
            table_style_cmds.append(("BACKGROUND", (0, row_idx), (-1, row_idx), ROW_ALT_BG))
    items_table.setStyle(TableStyle(table_style_cmds))
    story.append(items_table)
    story.append(Spacer(1, 6 * mm))

    # Tax & Discount Breakdown + Totals
    discount_val = invoice.discount_amount or Decimal("0.00")
    discount_str = (
        f"-{_fmt_money(discount_val, invoice.currency)}"
        if discount_val > Decimal("0.00")
        else _fmt_money(Decimal("0.00"), invoice.currency)
    )
    totals_data = [
        ["Subtotal", _fmt_money(invoice.subtotal, invoice.currency)],
        ["Discount", discount_str],
        [
            f"Tax ({float(invoice.tax_rate):g}%)",
            _fmt_money(invoice.tax_amount, invoice.currency),
        ],
        ["Total Amount", _fmt_money(invoice.total_amount, invoice.currency)],
        ["Amount Paid", _fmt_money(invoice.amount_paid, invoice.currency)],
        ["Balance Due", _fmt_money(invoice.balance_due, invoice.currency)],
    ]

    totals_table = Table(totals_data, colWidths=[44 * mm, 36 * mm], hAlign="RIGHT")
    totals_table.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (0, -1), "LEFT"),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LINEABOVE", (0, -3), (-1, -3), 0.8, NAVY),
                ("FONTNAME", (0, -3), (-1, -3), "Helvetica-Bold"),
                ("BACKGROUND", (0, -1), (-1, -1), SUBTLE_BLUE_BG),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("TEXTCOLOR", (0, -1), (-1, -1), BLUE_ACCENT),
            ]
        )
    )
    story.append(totals_table)

    # Recorded Payment History (if any)
    if getattr(invoice, "payments", None):
        story.append(Spacer(1, 7 * mm))
        story.append(Paragraph("RECORDED PAYMENTS", section_label))
        pay_rows = [["Date", "Method", "Reference", "Amount"]]
        for pay in invoice.payments:
            pay_rows.append(
                [
                    pay.payment_date.strftime("%b %d, %Y"),
                    pay.payment_method.replace("_", " ").title(),
                    escape(pay.reference or "-"),
                    _fmt_money(pay.amount, invoice.currency),
                ]
            )
        pay_table = Table(pay_rows, colWidths=[35 * mm, 45 * mm, 54 * mm, 40 * mm])
        pay_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), ROW_ALT_BG),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("ALIGN", (3, 0), (3, -1), "RIGHT"),
                    ("LINEBELOW", (0, 0), (-1, -1), 0.3, BORDER_GRAY),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(pay_table)

    story.append(Spacer(1, 8 * mm))

    if invoice.notes:
        story.append(Paragraph("NOTES", section_label))
        story.append(Paragraph(_esc_multiline(invoice.notes), normal_style))
        story.append(Spacer(1, 4 * mm))

    # Payment Instructions (always included)
    instruction_parts = []
    if invoice.terms:
        instruction_parts.append(_esc_multiline(invoice.terms))
    instruction_parts.append(
        f"Please quote invoice number <b>{escape(invoice.invoice_number)}</b> on your transfer or payment reference."
    )
    if issuer is not None and (issuer.business_email or issuer.email):
        contact = escape(issuer.business_email or issuer.email)
        instruction_parts.append(f"For billing inquiries, contact {contact}.")

    story.append(Paragraph("PAYMENT INSTRUCTIONS", section_label))
    story.append(Paragraph("<br/>".join(instruction_parts), muted_style))

    story.append(Spacer(1, 8 * mm))
    story.append(
        Paragraph(
            "Generated by SmartInvoice AI — Thank you for your business.",
            muted_style,
        )
    )

    doc.build(story)
    pdf_bytes = buffer.getvalue()
    buffer.close()
    return pdf_bytes
