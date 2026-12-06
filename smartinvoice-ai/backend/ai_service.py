"""Google Gemini GenAI service with controlled function calling, validation, and fallbacks."""

from __future__ import annotations

import json
import re
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.analytics_service import (
    build_financial_context_snapshot,
    build_monthly_business_insights_data,
    compare_current_vs_previous_month,
    get_average_invoice_metrics,
    get_highest_paying_clients,
    get_invoice_explanation_context,
    get_overdue_invoices_report,
    get_pending_and_unpaid_clients,
    get_this_month_earnings,
)
from backend.client_service import list_clients
from backend.config import get_settings
from backend.invoice_service import compute_invoice_totals, get_invoice
from backend.models import AIInteractionLog
from backend.prompts import (
    BUSINESS_INSIGHTS_SYSTEM_PROMPT,
    BUSINESS_INSIGHTS_USER_TEMPLATE,
    FINANCIAL_ASSISTANT_SYSTEM_PROMPT,
    FINANCIAL_ASSISTANT_USER_TEMPLATE,
    INVOICE_EXPLANATION_SYSTEM_PROMPT,
    INVOICE_EXPLANATION_USER_TEMPLATE,
    NL_INVOICE_SYSTEM_PROMPT,
    NL_INVOICE_USER_TEMPLATE,
    PAYMENT_REMINDER_SYSTEM_PROMPT,
    PAYMENT_REMINDER_USER_TEMPLATE,
)
from backend.schemas import (
    InvoiceItemCreate,
    NLInvoiceExtraction,
    NLInvoiceItemExtract,
    ReminderEmailOutput,
)
from utils.formatters import format_currency, format_date


class AIConfigurationError(RuntimeError):
    """Raised when GEMINI_API_KEY is missing or unconfigured."""


class GeminiRateLimitError(RuntimeError):
    """Raised when Gemini API returns a quota or rate-limit error."""


class GeminiServiceError(RuntimeError):
    """Raised when Gemini API call or structured validation fails."""


def _get_genai_client(custom_client: Any = None) -> Any:
    if custom_client is not None:
        return custom_client
    settings = get_settings()
    if not settings.is_ai_configured:
        raise AIConfigurationError(
            "Google Gemini API key is not configured. Add GEMINI_API_KEY to your .env file."
        )
    return genai.Client(api_key=settings.gemini_api_key)


def _classify_gemini_error(exc: Exception) -> Exception:
    """Map SDK/network errors to clean domain exceptions without leaking secrets."""
    if isinstance(exc, (AIConfigurationError, GeminiRateLimitError, GeminiServiceError)):
        return exc
    msg = str(exc).lower()
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", None)
        if code == 429 or "resource_exhausted" in msg or "rate limit" in msg or "quota" in msg:
            return GeminiRateLimitError(
                "Gemini API rate limit or quota reached. Please retry shortly."
            )
        return GeminiServiceError(f"Gemini API error ({code or 'unknown'}): {getattr(exc, 'message', str(exc))}")
    if "429" in msg or "resource_exhausted" in msg or "quota" in msg or "rate limit" in msg:
        return GeminiRateLimitError("Gemini API rate limit reached. Please retry shortly.")
    return GeminiServiceError(f"Gemini service unavailable: {exc}")


def _log_interaction(
    db: Session,
    user_id: int,
    interaction_type: str,
    prompt: str,
    response_text: str,
    model_name: str,
) -> None:
    log = AIInteractionLog(
        user_id=user_id,
        interaction_type=interaction_type,
        prompt=prompt,
        response=response_text,
        model_name=model_name,
    )
    db.add(log)
    db.flush()


# ---------------------------------------------------------------------------
# Controlled Whitelisted Tool Registry (Feature 1)
# ---------------------------------------------------------------------------

ANALYTICS_TOOL_DECLARATIONS = [
    types.FunctionDeclaration(
        name="get_this_month_earnings",
        description="Retrieve actual collected earnings and billed revenue for the current calendar month.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="get_pending_and_unpaid_clients",
        description="Retrieve total pending payments and list all clients with unpaid, partial, or overdue balances.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="get_overdue_invoices_report",
        description="Retrieve all overdue invoices with due dates, days overdue, client names, and balances due.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="compare_current_vs_previous_month",
        description="Compare current month's billed revenue and earnings received against last month with deltas and percentage changes.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="get_highest_paying_clients",
        description="Retrieve highest-paying clients ranked by actual payments received.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "limit": types.Schema(
                    type=types.Type.INTEGER,
                    description="Maximum number of top clients to return (default 5).",
                )
            },
        ),
    ),
    types.FunctionDeclaration(
        name="get_average_invoice_metrics",
        description="Retrieve average, highest, and lowest invoice values and overall collection rate.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={}),
    ),
    types.FunctionDeclaration(
        name="get_dashboard_overview_snapshot",
        description="Retrieve a broad overview of KPIs, monthly revenue series, top clients, aging buckets, and recent payments.",
        parameters=types.Schema(type=types.Type.OBJECT, properties={}),
    ),
]


def _execute_whitelisted_tool(
    db: Session, user_id: int, tool_name: str, args: Dict[str, Any] | None = None
) -> Dict[str, Any]:
    """Execute ONLY predefined Python analytics functions (never arbitrary SQL)."""
    safe_args = args or {}
    registry: Dict[str, Callable[[], Dict[str, Any]]] = {
        "get_this_month_earnings": lambda: get_this_month_earnings(db, user_id),
        "get_pending_and_unpaid_clients": lambda: get_pending_and_unpaid_clients(db, user_id),
        "get_overdue_invoices_report": lambda: get_overdue_invoices_report(db, user_id),
        "compare_current_vs_previous_month": lambda: compare_current_vs_previous_month(db, user_id),
        "get_highest_paying_clients": lambda: get_highest_paying_clients(
            db, user_id, limit=max(1, min(20, int(safe_args.get("limit", 5) or 5)))
        ),
        "get_average_invoice_metrics": lambda: get_average_invoice_metrics(db, user_id),
        "get_dashboard_overview_snapshot": lambda: build_financial_context_snapshot(db, user_id),
    }
    handler = registry.get(tool_name)
    if handler is None:
        raise ValueError(f"Tool '{tool_name}' is not in the whitelisted analytics registry.")
    return handler()


def _select_fallback_tools_for_question(question: str) -> List[str]:
    """Deterministically route a natural-language question to relevant backend tools."""
    q = question.lower()
    selected: List[str] = []
    if any(k in q for k in ("this month", "earned", "earn")):
        selected.append("get_this_month_earnings")
    if any(k in q for k in ("compare", "last month", "previous month", "growth")):
        selected.append("compare_current_vs_previous_month")
    if any(k in q for k in ("pending", "haven't paid", "havent paid", "unpaid", "owes", "owe")):
        selected.append("get_pending_and_unpaid_clients")
    if "overdue" in q:
        selected.append("get_overdue_invoices_report")
    if any(k in q for k in ("highest", "top client", "best client", "paying client")):
        selected.append("get_highest_paying_clients")
    if any(k in q for k in ("average", "avg")):
        selected.append("get_average_invoice_metrics")

    if not selected:
        selected.append("get_dashboard_overview_snapshot")
    return list(dict.fromkeys(selected))


def _format_fallback_assistant_response(
    db: Session, user_id: int, question: str, currency: str = "INR"
) -> Tuple[str, List[str]]:
    """Generate a deterministic natural-language answer from SQLite when Gemini is unavailable."""
    tools = _select_fallback_tools_for_question(question)
    sections: List[str] = []

    for tool_name in tools:
        data = _execute_whitelisted_tool(db, user_id, tool_name)
        if tool_name == "get_this_month_earnings":
            sections.append(
                f"**{data['month_label']} Performance:** Earned **{format_currency(data['earnings_received'], currency)}** "
                f"across {data['payment_count']} payment(s), with **{format_currency(data['billed_revenue'], currency)}** "
                f"billed across {data['invoice_count']} invoice(s)."
            )
        elif tool_name == "compare_current_vs_previous_month":
            cur = data["current_month"]
            prev = data["previous_month"]
            pct = (
                f" ({data['earnings_received_change_pct']:+}%)"
                if data["earnings_received_change_pct"] is not None
                else ""
            )
            sections.append(
                f"**Month-over-Month Comparison ({cur['month_label']} vs {prev['month_label']}):**\n"
                f"- Earnings Received: **{format_currency(cur['earnings_received'], currency)}** vs "
                f"{format_currency(prev['earnings_received'], currency)}{pct}\n"
                f"- Billed Revenue: **{format_currency(cur['billed_revenue'], currency)}** vs "
                f"{format_currency(prev['billed_revenue'], currency)}"
            )
        elif tool_name == "get_pending_and_unpaid_clients":
            clients = data["clients_with_unpaid_balances"]
            if not clients:
                sections.append("**Pending Payments:** You have no unpaid balances right now.")
            else:
                lines = [
                    f"- {c['client_name']}: **{format_currency(c['outstanding_balance'], currency)}** ({', '.join(c['invoice_numbers'])})"
                    for c in clients[:8]
                ]
                sections.append(
                    f"**Pending Payments:** Total pending is **{format_currency(data['total_pending_amount'], currency)}** "
                    f"across {data['open_invoice_count']} open invoice(s):\n" + "\n".join(lines)
                )
        elif tool_name == "get_overdue_invoices_report":
            items = data["overdue_invoices"]
            if not items:
                sections.append("**Overdue Invoices:** No overdue invoices at this time.")
            else:
                lines = [
                    f"- {i['invoice_number']} ({i['client_name']}): **{format_currency(i['balance_due'], i['currency'])}** "
                    f"— {i['days_overdue']} day(s) overdue (due {i['due_date']})"
                    for i in items[:8]
                ]
                sections.append(
                    f"**Overdue Invoices ({data['overdue_count']}):** Total overdue **{format_currency(data['total_overdue_amount'], currency)}**:\n"
                    + "\n".join(lines)
                )
        elif tool_name == "get_highest_paying_clients":
            ranked = data["top_paying_clients"]
            if not ranked:
                sections.append("**Highest-Paying Clients:** No client revenue recorded yet.")
            else:
                lines = [
                    f"{idx}. {c['client_name']} — Received: **{format_currency(c['total_paid'], currency)}** "
                    f"(Billed: {format_currency(c['total_billed'], currency)})"
                    for idx, c in enumerate(ranked, start=1)
                ]
                sections.append("**Highest-Paying Clients:**\n" + "\n".join(lines))
        elif tool_name == "get_average_invoice_metrics":
            sections.append(
                f"**Invoice Averages:** Average invoice value is **{format_currency(data['average_invoice_value'], currency)}** "
                f"across {data['active_invoice_count']} active invoice(s) "
                f"(Range: {format_currency(data['lowest_invoice_value'], currency)} – "
                f"{format_currency(data['highest_invoice_value'], currency)}; "
                f"Collection Rate: {data['collection_rate_pct']}%)."
            )
        else:
            kpis = data["kpis"]
            sections.append(
                f"**Financial Overview:** Billed **{format_currency(kpis['total_billed'], currency)}**, "
                f"Received **{format_currency(kpis['total_revenue'], currency)}** ({kpis['collection_rate_pct']}%), "
                f"Pending **{format_currency(kpis['pending_amount'], currency)}**, "
                f"Overdue **{format_currency(kpis['overdue_amount'], currency)}** ({kpis['overdue_count']} overdue)."
            )

    body = "\n\n".join(sections)
    return body, tools


# ---------------------------------------------------------------------------
# Feature 1: AI Financial Assistant (Controlled Function Calling)
# ---------------------------------------------------------------------------


def ask_financial_assistant_detailed(
    db: Session,
    user_id: int,
    question: str,
    chat_history: Optional[List[Dict[str, str]]] = None,
    custom_client: Any = None,
    allow_fallback: bool = True,
    currency: str = "INR",
) -> Dict[str, Any]:
    """Answer financial questions via controlled Gemini tool calling with deterministic fallback."""
    cleaned_q = question.strip()
    if not cleaned_q:
        raise ValueError("Please enter a question for the AI assistant.")

    settings = get_settings()
    history_block = ""
    if chat_history:
        recent_turns = chat_history[-6:]
        formatted = [
            f"{m['role'].upper()}: {m['content']}"
            for m in recent_turns
            if m.get("content")
        ]
        if formatted:
            history_block = "Recent conversation:\n" + "\n".join(formatted) + "\n\n"

    user_prompt = FINANCIAL_ASSISTANT_USER_TEMPLATE.format(
        history_block=history_block,
        question=cleaned_q,
    )

    tools_called: List[str] = []
    try:
        client = _get_genai_client(custom_client)
        contents: List[Any] = [
            types.Content(role="user", parts=[types.Part.from_text(text=user_prompt)])
        ]
        config = types.GenerateContentConfig(
            system_instruction=FINANCIAL_ASSISTANT_SYSTEM_PROMPT,
            tools=[types.Tool(function_declarations=ANALYTICS_TOOL_DECLARATIONS)],
            temperature=0.2,
        )

        answer = ""
        for _ in range(3):
            response = client.models.generate_content(
                model=settings.gemini_model,
                contents=contents,
                config=config,
            )
            fcalls = getattr(response, "function_calls", None)
            if fcalls:
                candidates = getattr(response, "candidates", None)
                if candidates and getattr(candidates[0], "content", None) is not None:
                    contents.append(candidates[0].content)
                else:
                    contents.append(
                        types.Content(
                            role="model",
                            parts=[
                                types.Part.from_function_call(
                                    name=fc.name, args=dict(fc.args or {})
                                )
                                for fc in fcalls
                            ],
                        )
                    )

                response_parts = []
                for fc in fcalls:
                    tools_called.append(fc.name)
                    tool_result = _execute_whitelisted_tool(
                        db, user_id, fc.name, dict(fc.args or {})
                    )
                    response_parts.append(
                        types.Part.from_function_response(
                            name=fc.name,
                            response={"result": tool_result},
                        )
                    )
                contents.append(types.Content(role="user", parts=response_parts))
                continue

            answer = (getattr(response, "text", None) or "").strip()
            break

        if not answer:
            raise GeminiServiceError("Gemini returned an empty response.")

        _log_interaction(
            db=db,
            user_id=user_id,
            interaction_type="chat",
            prompt=cleaned_q,
            response_text=answer,
            model_name=settings.gemini_model,
        )
        return {
            "answer": answer,
            "tools_called": tools_called,
            "source": "gemini",
            "model": settings.gemini_model,
            "fallback_reason": None,
        }
    except Exception as exc:
        classified = _classify_gemini_error(exc)
        if not allow_fallback:
            raise classified
        fallback_answer, fb_tools = _format_fallback_assistant_response(
            db, user_id, cleaned_q, currency=currency
        )
        _log_interaction(
            db=db,
            user_id=user_id,
            interaction_type="chat",
            prompt=cleaned_q,
            response_text=fallback_answer,
            model_name="deterministic-fallback",
        )
        return {
            "answer": fallback_answer,
            "tools_called": fb_tools,
            "source": "fallback",
            "model": "deterministic-fallback",
            "fallback_reason": str(classified),
        }


def ask_financial_assistant(
    db: Session,
    user_id: int,
    question: str,
    chat_history: Optional[List[Dict[str, str]]] = None,
    custom_client: Any = None,
    allow_fallback: bool = False,
) -> str:
    """Backward-compatible wrapper returning the assistant response text."""
    res = ask_financial_assistant_detailed(
        db=db,
        user_id=user_id,
        question=question,
        chat_history=chat_history,
        custom_client=custom_client,
        allow_fallback=allow_fallback,
    )
    return res["answer"]


# ---------------------------------------------------------------------------
# Feature 2: Natural Language Invoice Creation (Preview + Confirmation)
# ---------------------------------------------------------------------------


def _fallback_parse_invoice_text(
    text: str, default_currency: str = "INR"
) -> NLInvoiceExtraction:
    """Heuristic fallback parser when Gemini is unavailable or rate-limited."""
    cleaned = " ".join(text.strip().split())

    # Client name: "for <Client> for <Description>" or "to <Client>"
    client_match = re.search(
        r"(?:for|to)\s+([A-Za-z0-9 &.,'-]+?)(?=\s+(?:for|worth|amounting|of|due|with|tax|gst|$))",
        cleaned,
        flags=re.IGNORECASE,
    )
    client_name = client_match.group(1).strip(" ,.") if client_match else "New Client"

    # Description: second "for <desc>" before worth/of/due/rs
    desc_match = re.search(
        r"(?:for|to)\s+[A-Za-z0-9 &.,'-]+?\s+for\s+(.+?)(?=\s+(?:worth|amounting|of|at|@|rs\.?|inr|\$|€|£|due|with|tax|gst|$))",
        cleaned,
        flags=re.IGNORECASE,
    )
    description = desc_match.group(1).strip(" ,.") if desc_match else "Professional Services"

    # Amount: "worth Rs. 15000" / "INR 15,000" / "15000"
    amt_match = re.search(
        r"(?:worth|amount(?:ing)?(?:\s+to)?|for|rs\.?|inr|\$|€|£)\s*(?:rs\.?|inr|\$|€|£)?\s*([\d,]+(?:\.\d{1,2})?)",
        cleaned,
        flags=re.IGNORECASE,
    )
    if amt_match:
        unit_price = Decimal(amt_match.group(1).replace(",", ""))
    else:
        num_fallback = re.search(r"([\d,]+(?:\.\d{1,2})?)", cleaned)
        unit_price = Decimal(num_fallback.group(1).replace(",", "")) if num_fallback else Decimal("0.00")

    due_match = re.search(r"due\s+in\s+(\d+)\s+days?", cleaned, flags=re.IGNORECASE)
    due_in_days = int(due_match.group(1)) if due_match else 14
    without_due = re.sub(r"due\s+in\s+\d+\s+days?", "", cleaned, flags=re.IGNORECASE)

    qty_match = re.search(
        r"(\d+(?:\.\d+)?)\s*(?:x|hours?|hrs?|units?)\b", without_due, flags=re.IGNORECASE
    )
    quantity = Decimal(qty_match.group(1)) if qty_match else Decimal("1")

    tax_match = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:tax|gst|vat)?", cleaned, flags=re.IGNORECASE)
    tax_rate = Decimal(tax_match.group(1)) if tax_match else Decimal("0.00")

    currency = default_currency.upper()
    if re.search(r"\b(?:rs\.?|inr|rupees?)\b|₹", cleaned, flags=re.IGNORECASE):
        currency = "INR"
    elif "$" in cleaned or re.search(r"\busd\b", cleaned, flags=re.IGNORECASE):
        currency = "USD"

    return NLInvoiceExtraction(
        client_name=client_name,
        items=[
            NLInvoiceItemExtract(
                description=description,
                quantity=quantity,
                unit_price=unit_price,
            )
        ],
        due_in_days=due_in_days,
        tax_rate=tax_rate,
        discount_amount=Decimal("0.00"),
        currency=currency,
    )


def _match_existing_client(clients: List[Any], extracted_name: str) -> Any | None:
    target = extracted_name.strip().lower()
    if not target:
        return None
    for c in clients:
        if c.name.strip().lower() == target or (c.company and c.company.strip().lower() == target):
            return c
    for c in clients:
        if target in c.name.strip().lower() or (c.company and target in c.company.strip().lower()):
            return c
    return None


def extract_invoice_from_natural_language(
    db: Session,
    user_id: int,
    user_text: str,
    default_currency: str = "INR",
    custom_client: Any = None,
    allow_fallback: bool = True,
    as_of: date | None = None,
) -> Dict[str, Any]:
    """Extract and validate a draft invoice preview from natural language without saving it."""
    cleaned_text = user_text.strip()
    if not cleaned_text:
        raise ValueError("Please describe the invoice you want to create.")

    today = as_of or date.today()
    settings = get_settings()
    existing_clients = list_clients(db, user_id)
    known_client_names = ", ".join(c.name for c in existing_clients) or "None yet"

    system_prompt = NL_INVOICE_SYSTEM_PROMPT.format(today=today.isoformat())
    user_prompt = NL_INVOICE_USER_TEMPLATE.format(
        today=today.isoformat(),
        default_currency=default_currency.upper(),
        known_clients=known_client_names,
        user_text=cleaned_text,
    )

    extraction: NLInvoiceExtraction
    source = "gemini"
    fallback_reason: Optional[str] = None

    try:
        client = _get_genai_client(custom_client)
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=NLInvoiceExtraction,
                temperature=0.1,
            ),
        )
        raw_text = (getattr(response, "text", None) or "").strip()
        if not raw_text:
            raise GeminiServiceError("Gemini returned empty JSON for invoice extraction.")
        extraction = NLInvoiceExtraction.model_validate_json(raw_text)
    except (ValidationError, json.JSONDecodeError) as exc:
        classified = GeminiServiceError(f"Model output failed schema validation: {exc}")
        if not allow_fallback:
            raise classified
        extraction = _fallback_parse_invoice_text(cleaned_text, default_currency=default_currency)
        source = "fallback"
        fallback_reason = str(classified)
    except Exception as exc:
        classified = _classify_gemini_error(exc)
        if not allow_fallback:
            raise classified
        extraction = _fallback_parse_invoice_text(cleaned_text, default_currency=default_currency)
        source = "fallback"
        fallback_reason = str(classified)

    # Deterministic date & total calculation outside the LLM
    issue_dt = today
    if extraction.due_in_days is not None:
        due_dt = issue_dt + timedelta(days=extraction.due_in_days)
    elif extraction.due_date is not None and extraction.due_date >= issue_dt:
        due_dt = extraction.due_date
    else:
        due_dt = issue_dt + timedelta(days=14)

    validated_items = [
        InvoiceItemCreate(
            description=it.description,
            quantity=it.quantity,
            unit_price=it.unit_price,
        )
        for it in extraction.items
    ]
    subtotal, tax_amount, discount_amount, total_amount, _ = compute_invoice_totals(
        validated_items,
        extraction.tax_rate,
        extraction.discount_amount,
    )

    matched_client = _match_existing_client(existing_clients, extraction.client_name)

    _log_interaction(
        db=db,
        user_id=user_id,
        interaction_type="nl_invoice_extract",
        prompt=cleaned_text,
        response_text=extraction.model_dump_json(),
        model_name=settings.gemini_model if source == "gemini" else "deterministic-fallback",
    )

    return {
        "extraction": extraction,
        "matched_client": matched_client,
        "issue_date": issue_dt,
        "due_date": due_dt,
        "totals": {
            "subtotal": subtotal,
            "discount_amount": discount_amount,
            "tax_amount": tax_amount,
            "total_amount": total_amount,
        },
        "source": source,
        "fallback_reason": fallback_reason,
    }


# ---------------------------------------------------------------------------
# Feature 3: AI Business Insights (Current vs. Previous Month)
# ---------------------------------------------------------------------------


def _fallback_business_insights(data: Dict[str, Any], currency: str = "INR") -> str:
    kpis = data["overall_kpis"]
    mom = data["month_over_month_comparison"]
    cur = mom["current_month"]
    prev = mom["previous_month"]
    overdue = data["outstanding_and_overdue"]
    top_clients = data["client_revenue_distribution"]

    top_line = (
        f"Top client is **{top_clients[0]['client_name']}** ({top_clients[0]['revenue_share_pct']}% of billed revenue)."
        if top_clients
        else "No client revenue recorded yet."
    )

    return (
        "### Monthly Business Insights (Verified Summary)\n\n"
        f"- **Revenue Performance ({cur['month_label']} vs. {prev['month_label']}):** "
        f"Billed **{format_currency(cur['billed_revenue'], currency)}** vs. "
        f"{format_currency(prev['billed_revenue'], currency)} last month. "
        f"Collected **{format_currency(cur['earnings_received'], currency)}** vs. "
        f"{format_currency(prev['earnings_received'], currency)} last month.\n"
        f"- **Collection Performance:** Overall collection rate is **{kpis['collection_rate_pct']}%** "
        f"({format_currency(kpis['total_revenue'], currency)} collected of {format_currency(kpis['total_billed'], currency)} billed).\n"
        f"- **Outstanding & Overdue:** Pending balance is **{format_currency(overdue['pending_amount'], currency)}**, "
        f"with **{format_currency(overdue['overdue_amount'], currency)}** overdue across {overdue['overdue_count']} invoice(s).\n"
        f"- **Client Revenue Distribution:** {top_line}"
    )


def generate_business_insights(
    db: Session,
    user_id: int,
    custom_client: Any = None,
    allow_fallback: bool = True,
    currency: str = "INR",
) -> Dict[str, Any]:
    """Generate monthly business insights with current-vs-previous-month deterministic comparison."""
    settings = get_settings()
    data = build_monthly_business_insights_data(db, user_id)
    user_prompt = BUSINESS_INSIGHTS_USER_TEMPLATE.format(
        insights_json=json.dumps(data, indent=2)
    )

    try:
        client = _get_genai_client(custom_client)
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=BUSINESS_INSIGHTS_SYSTEM_PROMPT,
                temperature=0.25,
            ),
        )
        text = (getattr(response, "text", None) or "").strip()
        if not text:
            raise GeminiServiceError("Gemini returned an empty insights report.")

        _log_interaction(
            db=db,
            user_id=user_id,
            interaction_type="insight",
            prompt="Generate monthly AI business insights",
            response_text=text,
            model_name=settings.gemini_model,
        )
        return {
            "insights_markdown": text,
            "data": data,
            "snapshot": data,
            "source": "gemini",
            "model": settings.gemini_model,
            "fallback_reason": None,
        }
    except Exception as exc:
        classified = _classify_gemini_error(exc)
        if not allow_fallback:
            raise classified
        fb_text = _fallback_business_insights(data, currency=currency)
        _log_interaction(
            db=db,
            user_id=user_id,
            interaction_type="insight",
            prompt="Generate monthly AI business insights",
            response_text=fb_text,
            model_name="deterministic-fallback",
        )
        return {
            "insights_markdown": fb_text,
            "data": data,
            "snapshot": data,
            "source": "fallback",
            "model": "deterministic-fallback",
            "fallback_reason": str(classified),
        }


def generate_financial_insights(
    db: Session,
    user_id: int,
    custom_client: Any = None,
    allow_fallback: bool = False,
) -> Dict[str, Any]:
    """Alias preserving compatibility with callers expecting generate_financial_insights."""
    return generate_business_insights(
        db=db,
        user_id=user_id,
        custom_client=custom_client,
        allow_fallback=allow_fallback,
    )


# ---------------------------------------------------------------------------
# Feature 4: AI Payment Reminder Generator (Friendly, Professional, Firm)
# ---------------------------------------------------------------------------


def _normalize_tone(tone: str) -> str:
    t = (tone or "Professional").strip().lower()
    if t in {"friendly", "polite", "warm"}:
        return "Friendly"
    if t in {"firm", "urgent", "strict"}:
        return "Firm"
    return "Professional"


def _fallback_payment_reminder(ctx: Dict[str, Any], tone: str) -> ReminderEmailOutput:
    client_name = ctx["client_name"]
    inv_no = ctx["invoice_number"]
    amt = format_currency(ctx["balance_due"], ctx["currency"])
    due_str = ctx["due_date"]
    days_overdue = ctx["days_overdue"]

    if tone == "Friendly":
        subject = f"Friendly reminder: Invoice {inv_no} ({amt})"
        overdue_line = (
            f"which passed its due date ({due_str}) {days_overdue} day(s) ago"
            if days_overdue > 0
            else f"due on {due_str}"
        )
        body = (
            f"Hi {client_name},\n\n"
            f"Hope you're doing well! This is a quick friendly reminder regarding invoice {inv_no} "
            f"for an outstanding balance of {amt}, {overdue_line}.\n\n"
            "If you have already initiated the payment, please disregard this note. Otherwise, could you "
            "share an update on when we can expect it?\n\n"
            "Thank you so much!\nBest regards"
        )
    elif tone == "Firm":
        subject = f"Action Required: Overdue Invoice {inv_no} – {amt} Due"
        status_phrase = (
            f"is now {days_overdue} day(s) overdue (original due date: {due_str})"
            if days_overdue > 0
            else f"is due on {due_str}"
        )
        body = (
            f"Dear {client_name},\n\n"
            f"Our records indicate that invoice {inv_no} with an outstanding balance of {amt} "
            f"{status_phrase}.\n\n"
            "Please arrange immediate settlement of this balance and reply with the transaction reference "
            "once processed so we can update your account promptly.\n\n"
            "Sincerely,\nBilling & Accounts"
        )
    else:
        subject = f"Payment Reminder: Invoice {inv_no} – Balance {amt}"
        timing = (
            f"This invoice was due on {due_str} ({days_overdue} day(s) overdue)."
            if days_overdue > 0
            else f"Payment is scheduled for {due_str}."
        )
        body = (
            f"Dear {client_name},\n\n"
            f"This is a courtesy reminder regarding invoice {inv_no} for an outstanding amount of {amt}. "
            f"{timing}\n\n"
            "Please remit payment at your earliest convenience and include the invoice number in your transfer reference.\n\n"
            "Thank you for your business.\nBest regards"
        )

    return ReminderEmailOutput(subject=subject, body=body)


def generate_payment_reminder(
    db: Session,
    user_id: int,
    invoice_id: int,
    tone: str = "Professional",
    custom_client: Any = None,
    allow_fallback: bool = True,
) -> Dict[str, Any]:
    """Generate a validated payment reminder email in Friendly, Professional, or Firm tone."""
    invoice = get_invoice(db, user_id, invoice_id)
    if invoice is None:
        raise ValueError("Invoice not found or access denied.")

    norm_tone = _normalize_tone(tone)
    today = date.today()
    days_overdue = max(0, (today - invoice.due_date).days) if invoice.due_date < today else 0
    client_name = invoice.client.name if invoice.client else "Valued Client"

    reminder_ctx = {
        "client_name": client_name,
        "client_company": invoice.client.company if invoice.client else None,
        "invoice_number": invoice.invoice_number,
        "outstanding_amount": float(invoice.balance_due),
        "balance_due": float(invoice.balance_due),
        "currency": invoice.currency,
        "due_date": invoice.due_date.isoformat(),
        "due_date_formatted": format_date(invoice.due_date),
        "days_overdue": days_overdue,
        "status": invoice.status,
        "tone": norm_tone,
    }

    settings = get_settings()
    user_prompt = PAYMENT_REMINDER_USER_TEMPLATE.format(
        tone=norm_tone,
        reminder_json=json.dumps(reminder_ctx, indent=2),
    )

    source = "gemini"
    fallback_reason: Optional[str] = None
    output: ReminderEmailOutput

    try:
        client = _get_genai_client(custom_client)
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=PAYMENT_REMINDER_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=ReminderEmailOutput,
                temperature=0.35,
            ),
        )
        raw_text = (getattr(response, "text", None) or "").strip()
        if not raw_text:
            raise GeminiServiceError("Gemini returned empty output for payment reminder.")

        # Support both JSON schema output and plain text mocks cleanly
        if raw_text.startswith("{"):
            output = ReminderEmailOutput.model_validate_json(raw_text)
        else:
            output = ReminderEmailOutput(
                subject=f"Payment Reminder: Invoice {invoice.invoice_number}",
                body=raw_text,
            )
    except (ValidationError, json.JSONDecodeError) as exc:
        classified = GeminiServiceError(f"Reminder output failed validation: {exc}")
        if not allow_fallback:
            raise classified
        output = _fallback_payment_reminder(reminder_ctx, norm_tone)
        source = "fallback"
        fallback_reason = str(classified)
    except Exception as exc:
        classified = _classify_gemini_error(exc)
        if not allow_fallback:
            raise classified
        output = _fallback_payment_reminder(reminder_ctx, norm_tone)
        source = "fallback"
        fallback_reason = str(classified)

    formatted_email = f"Subject: {output.subject}\n\n{output.body}"
    _log_interaction(
        db=db,
        user_id=user_id,
        interaction_type="reminder_draft",
        prompt=f"Generate {norm_tone} reminder for {invoice.invoice_number}",
        response_text=formatted_email,
        model_name=settings.gemini_model if source == "gemini" else "deterministic-fallback",
    )

    return {
        "subject": output.subject,
        "body": output.body,
        "formatted_email": formatted_email,
        "tone": norm_tone,
        "metadata": reminder_ctx,
        "source": source,
        "fallback_reason": fallback_reason,
    }


def draft_payment_reminder(
    db: Session,
    user_id: int,
    invoice_id: int,
    tone: str = "Professional",
    custom_client: Any = None,
    allow_fallback: bool = False,
) -> str:
    """Backward-compatible wrapper returning formatted Subject + Body reminder text."""
    res = generate_payment_reminder(
        db=db,
        user_id=user_id,
        invoice_id=invoice_id,
        tone=tone,
        custom_client=custom_client,
        allow_fallback=allow_fallback,
    )
    return res["formatted_email"]


# ---------------------------------------------------------------------------
# Feature 5: AI Invoice Explanation
# ---------------------------------------------------------------------------


def _fallback_invoice_explanation(ctx: Dict[str, Any], question: str) -> str:
    b = ctx["breakdown"]
    cur = ctx["currency"]
    lines = [
        f"- {it['description']}: {it['quantity']:g} × {format_currency(it['unit_price'], cur)} = {format_currency(it['line_total'], cur)}"
        for it in ctx["line_items"]
    ]
    payments_str = (
        "\n".join(
            f"- {p['payment_date']}: {format_currency(p['amount'], cur)} via {p['payment_method']}"
            for p in ctx["payments_applied"]
        )
        if ctx["payments_applied"]
        else "- No payments applied yet."
    )
    return (
        f"### Invoice {ctx['invoice_number']} Breakdown ({ctx['status'].upper()})\n\n"
        f"**Question:** {question}\n\n"
        f"**Line Items:**\n" + "\n".join(lines) + "\n\n"
        f"**Tax & Billing Math:**\n"
        f"- Subtotal: {format_currency(b['subtotal'], cur)}\n"
        f"- Discount: -{format_currency(b['discount_amount'], cur)}\n"
        f"- Taxable Base: {format_currency(b['taxable_amount_after_discount'], cur)}\n"
        f"- Tax ({b['tax_rate_pct']:g}%): {format_currency(b['tax_amount'], cur)}\n"
        f"- **Grand Total:** {format_currency(b['total_amount'], cur)}\n"
        f"- Amount Paid: {format_currency(b['amount_paid'], cur)}\n"
        f"- **Balance Due:** {format_currency(b['balance_due'], cur)}\n\n"
        f"**Payments Applied:**\n{payments_str}\n\n"
        f"**Payment Terms:** {ctx['terms'] or 'Standard terms apply.'}"
    )


def explain_invoice(
    db: Session,
    user_id: int,
    invoice_id: int,
    question: str,
    custom_client: Any = None,
    allow_fallback: bool = True,
) -> Dict[str, Any]:
    """Explain invoice details, taxes, payment terms, and billing breakdowns."""
    cleaned_q = question.strip() or "Explain the full billing, tax, and payment breakdown of this invoice."
    ctx = get_invoice_explanation_context(db, user_id, invoice_id)
    settings = get_settings()

    user_prompt = INVOICE_EXPLANATION_USER_TEMPLATE.format(
        invoice_json=json.dumps(ctx, indent=2),
        question=cleaned_q,
    )

    try:
        client = _get_genai_client(custom_client)
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=INVOICE_EXPLANATION_SYSTEM_PROMPT,
                temperature=0.2,
            ),
        )
        answer = (getattr(response, "text", None) or "").strip()
        if not answer:
            raise GeminiServiceError("Gemini returned an empty invoice explanation.")

        _log_interaction(
            db=db,
            user_id=user_id,
            interaction_type="invoice_explanation",
            prompt=f"{ctx['invoice_number']}: {cleaned_q}",
            response_text=answer,
            model_name=settings.gemini_model,
        )
        return {
            "explanation": answer,
            "context": ctx,
            "source": "gemini",
            "model": settings.gemini_model,
            "fallback_reason": None,
        }
    except Exception as exc:
        classified = _classify_gemini_error(exc)
        if not allow_fallback:
            raise classified
        fb = _fallback_invoice_explanation(ctx, cleaned_q)
        _log_interaction(
            db=db,
            user_id=user_id,
            interaction_type="invoice_explanation",
            prompt=f"{ctx['invoice_number']}: {cleaned_q}",
            response_text=fb,
            model_name="deterministic-fallback",
        )
        return {
            "explanation": fb,
            "context": ctx,
            "source": "fallback",
            "model": "deterministic-fallback",
            "fallback_reason": str(classified),
        }


def list_recent_ai_logs(
    db: Session, user_id: int, limit: int = 10
) -> List[AIInteractionLog]:
    """Retrieve recent AI interaction logs scoped to user_id."""
    return list(
        db.scalars(
            select(AIInteractionLog)
            .where(AIInteractionLog.user_id == user_id)
            .order_by(AIInteractionLog.created_at.desc(), AIInteractionLog.id.desc())
            .limit(limit)
        ).all()
    )
