"""Tests for all 5 GenAI features, controlled tool calling, schema validation, and fallbacks."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace
import pytest

from backend.ai_service import (
    AIConfigurationError,
    GeminiServiceError,
    _execute_whitelisted_tool,
    ask_financial_assistant,
    ask_financial_assistant_detailed,
    draft_payment_reminder,
    explain_invoice,
    extract_invoice_from_natural_language,
    generate_business_insights,
    generate_financial_insights,
    generate_payment_reminder,
    list_recent_ai_logs,
)
from backend.client_service import create_client
from backend.invoice_service import create_invoice, list_invoices
from backend.payment_service import record_payment
from backend.schemas import (
    ClientCreate,
    InvoiceCreate,
    InvoiceItemCreate,
    PaymentCreate,
    PaymentMethod,
)


class _FakeModels:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def generate_content(self, model, contents, config):
        self.calls.append({"model": model, "contents": contents, "config": config})
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class _FakeGenAIClient:
    def __init__(self, responses):
        self.models = _FakeModels(responses)


def test_feature1_controlled_function_calling_two_turn(db_session, user_a):
    client = create_client(
        db_session, user_a.id, ClientCreate(name="Rahul Sharma", email="rahul@test.in")
    )
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=15),
            currency="INR",
            items=[InvoiceItemCreate(description="Website", quantity=Decimal("1"), unit_price=Decimal("15000"))],
        ),
    )
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("5000"),
            payment_date=date.today(),
            payment_method=PaymentMethod.UPI,
        ),
    )

    # Turn 1: Gemini requests whitelisted tool get_pending_and_unpaid_clients
    # Turn 2: Gemini produces grounded answer from tool output
    fake_client = _FakeGenAIClient(
        [
            SimpleNamespace(
                function_calls=[SimpleNamespace(name="get_pending_and_unpaid_clients", args={})],
                candidates=[SimpleNamespace(content=None)],
                text=None,
            ),
            SimpleNamespace(
                function_calls=None,
                text="Rahul Sharma currently has ₹10,000.00 pending on INV-2026-0001.",
            ),
        ]
    )

    res = ask_financial_assistant_detailed(
        db_session,
        user_a.id,
        "Which clients haven't paid?",
        custom_client=fake_client,
        allow_fallback=False,
    )
    assert res["source"] == "gemini"
    assert res["tools_called"] == ["get_pending_and_unpaid_clients"]
    assert "Rahul Sharma" in res["answer"]
    assert len(fake_client.models.calls) == 2

    # Unlisted/arbitrary tools are strictly blocked
    with pytest.raises(ValueError, match="not in the whitelisted"):
        _execute_whitelisted_tool(db_session, user_a.id, "execute_raw_sql", {})


def test_feature1_rate_limit_triggers_graceful_fallback(db_session, user_a):
    client = create_client(
        db_session, user_a.id, ClientCreate(name="Priya Nair", email="priya@test.in")
    )
    create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date.today() - timedelta(days=20),
            due_date=date.today() - timedelta(days=5),
            currency="INR",
            items=[InvoiceItemCreate(description="Design", quantity=Decimal("1"), unit_price=Decimal("8000"))],
        ),
    )

    fake_rate_limited = _FakeGenAIClient([RuntimeError("429 RESOURCE_EXHAUSTED: rate limit")])
    res = ask_financial_assistant_detailed(
        db_session,
        user_a.id,
        "Which invoices are overdue?",
        custom_client=fake_rate_limited,
        allow_fallback=True,
        currency="INR",
    )
    assert res["source"] == "fallback"
    assert "Priya Nair" in res["answer"]
    assert "8,000.00" in res["answer"]
    assert "rate limit" in res["fallback_reason"].lower()


def test_feature2_nl_invoice_extraction_preview_and_no_autosave(db_session, user_a):
    # Gemini returns validated JSON matching NLInvoiceExtraction
    json_payload = (
        '{"client_name": "Rahul Sharma", '
        '"items": [{"description": "Website development", "quantity": 1, "unit_price": 15000}], '
        '"due_in_days": 15, "tax_rate": 18, "discount_amount": 0, "currency": "INR"}'
    )
    fake_client = _FakeGenAIClient([SimpleNamespace(text=json_payload)])

    preview = extract_invoice_from_natural_language(
        db_session,
        user_a.id,
        "Create an invoice for Rahul Sharma for website development worth Rs. 15000 with 18% GST, due in 15 days.",
        custom_client=fake_client,
        as_of=date(2026, 6, 1),
    )
    assert preview["source"] == "gemini"
    assert preview["extraction"].client_name == "Rahul Sharma"
    assert preview["due_date"] == date(2026, 6, 16)
    # Deterministic backend calculates tax and total outside LLM
    assert preview["totals"]["subtotal"] == Decimal("15000.00")
    assert preview["totals"]["tax_amount"] == Decimal("2700.00")
    assert preview["totals"]["total_amount"] == Decimal("17700.00")
    # Must NEVER save invoice automatically without user confirmation
    assert list_invoices(db_session, user_a.id) == []

    # Also test fallback heuristic parser when Gemini is unavailable
    fb_preview = extract_invoice_from_natural_language(
        db_session,
        user_a.id,
        "Create an invoice for Rahul Sharma for website development worth Rs. 15000, due in 15 days.",
        custom_client=_FakeGenAIClient([RuntimeError("Service unavailable")]),
        allow_fallback=True,
        as_of=date(2026, 6, 1),
    )
    assert fb_preview["source"] == "fallback"
    assert fb_preview["extraction"].client_name == "Rahul Sharma"
    assert fb_preview["totals"]["subtotal"] == Decimal("15000.00")
    assert fb_preview["due_date"] == date(2026, 6, 16)


def test_feature3_business_insights_and_mom_comparison(db_session, user_a):
    client = create_client(db_session, user_a.id, ClientCreate(name="Apex Co", email="ap@apex.in"))
    today = date.today()
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=today,
            due_date=today + timedelta(days=10),
            currency="INR",
            items=[InvoiceItemCreate(description="Audit", quantity=Decimal("1"), unit_price=Decimal("12000"))],
        ),
    )
    record_payment(
        db_session,
        user_a.id,
        PaymentCreate(
            invoice_id=inv.id,
            amount=Decimal("12000"),
            payment_date=today,
            payment_method=PaymentMethod.BANK_TRANSFER,
        ),
    )

    fake_client = _FakeGenAIClient([SimpleNamespace(text="## Monthly Insights\nStrong collection.")])
    res = generate_business_insights(db_session, user_a.id, custom_client=fake_client)
    assert res["source"] == "gemini"
    assert "Monthly Insights" in res["insights_markdown"]
    assert res["data"]["month_over_month_comparison"]["current_month"]["earnings_received"] == 12000.0

    # Alias check
    res2 = generate_financial_insights(
        db_session,
        user_a.id,
        custom_client=_FakeGenAIClient([SimpleNamespace(text="Summary ok.")]),
    )
    assert res2["insights_markdown"] == "Summary ok."


def test_feature4_payment_reminder_tones_and_feature5_invoice_explanation(db_session, user_a):
    client = create_client(db_session, user_a.id, ClientCreate(name="Zenith Co", email="ap@zenith.in"))
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date.today() - timedelta(days=20),
            due_date=date.today() - timedelta(days=5),
            currency="INR",
            tax_rate=Decimal("18.0"),
            discount_amount=Decimal("200.00"),
            items=[InvoiceItemCreate(description="Consulting", quantity=Decimal("1"), unit_price=Decimal("1200"))],
        ),
    )

    for tone in ("Friendly", "Professional", "Firm"):
        fake_rem = _FakeGenAIClient(
            [SimpleNamespace(text=f'{{"subject": "{tone} Reminder {inv.invoice_number}", "body": "Please pay balance."}}')]
        )
        rem = generate_payment_reminder(
            db_session, user_a.id, inv.id, tone=tone, custom_client=fake_rem
        )
        assert rem["tone"] == tone
        assert rem["metadata"]["days_overdue"] == 5
        assert inv.invoice_number in rem["subject"]

    # Backward-compatible string wrapper
    rem_str = draft_payment_reminder(
        db_session,
        user_a.id,
        inv.id,
        tone="polite",
        custom_client=_FakeGenAIClient(
            [SimpleNamespace(text='{"subject": "Reminder", "body": "Kindly settle invoice."}')]
        ),
    )
    assert "Subject: Reminder" in rem_str

    # Feature 5: Invoice explanation (both Gemini & fallback)
    exp = explain_invoice(
        db_session,
        user_a.id,
        inv.id,
        "How was GST calculated?",
        custom_client=_FakeGenAIClient([SimpleNamespace(text="18% GST applied on 1000 after 200 discount = 180.")]),
    )
    assert exp["source"] == "gemini"
    assert exp["context"]["breakdown"]["tax_amount"] == 180.0

    exp_fb = explain_invoice(
        db_session,
        user_a.id,
        inv.id,
        "Summarize invoice",
        custom_client=_FakeGenAIClient([RuntimeError("Offline")]),
        allow_fallback=True,
    )
    assert exp_fb["source"] == "fallback"
    assert inv.invoice_number in exp_fb["explanation"]

    logs = list_recent_ai_logs(db_session, user_a.id, limit=20)
    assert len(logs) >= 6


def test_missing_api_key_raises_clean_configuration_error(db_session, user_a, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "your_gemini_api_key_here")
    with pytest.raises(AIConfigurationError):
        ask_financial_assistant(db_session, user_a.id, "What is my revenue?", allow_fallback=False)


def test_ai_response_validation_rejects_malformed_model_json(db_session, user_a):
    bad_json = '{"client_name": "Test", "items": []}'  # invalid: empty items list
    with pytest.raises(GeminiServiceError, match="schema validation"):
        extract_invoice_from_natural_language(
            db_session,
            user_a.id,
            "Create an invoice for Test",
            custom_client=_FakeGenAIClient([SimpleNamespace(text=bad_json)]),
            allow_fallback=False,
        )

    client = create_client(db_session, user_a.id, ClientCreate(name="Val Co", email="v@val.in"))
    inv = create_invoice(
        db_session,
        user_a.id,
        InvoiceCreate(
            client_id=client.id,
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=7),
            items=[InvoiceItemCreate(description="Work", quantity=Decimal("1"), unit_price=Decimal("500"))],
        ),
    )
    bad_reminder_json = '{"subject": "Hi", "body": "short"}'  # body < 10 chars fails validation
    with pytest.raises(GeminiServiceError, match="failed validation"):
        generate_payment_reminder(
            db_session,
            user_a.id,
            inv.id,
            tone="Professional",
            custom_client=_FakeGenAIClient([SimpleNamespace(text=bad_reminder_json)]),
            allow_fallback=False,
        )
