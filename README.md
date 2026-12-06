# SmartInvoice AI

SmartInvoice AI is an invoice tracking and financial analytics web app built for freelancers and small teams. It combines a SQLite + SQLAlchemy backend for deterministic billing math with Google Gemini for natural-language queries, draft invoice extraction, payment reminders, and monthly summaries.

Indian Rupees (`₹` / `INR`) is set as the default currency, though individual invoices and workspaces can use other currencies.

## What it does

- **Dashboard (`app.py`)**: Shows six core metrics (total revenue, amount received, pending payments, overdue amount, total invoices, total clients), Plotly charts (monthly earnings trend, paid vs. unpaid split, monthly invoice counts, top 5 clients), and recent invoices, payments, and upcoming due dates.
- **Invoices & Create Invoice**: Auto-generates sequential invoice numbers (`INV-YYYY-XXXX`), supports multi-row line items, calculates subtotals, discounts, and GST/taxes in Python (`Decimal`), filters by client/date/status, protects recorded payments when editing invoices, and exports PDFs with ReportLab.
- **Clients**: Full client CRUD with optional GSTIN, per-client invoice and payment history, and a delete guard so clients with existing invoices cannot be removed accidentally.
- **Payments**: Supports multiple partial payments per invoice across Cash, UPI, Bank Transfer, Card, and Other. Automatically updates invoice status (`unpaid` → `partial` → `paid`, or `overdue` when past due) and blocks overpayments.
- **Earnings & Analytics**: Date-preset and custom range filters for total invoiced/collected/outstanding amounts, monthly and quarterly revenue charts, AR aging buckets, client-wise breakdown, overdue metrics, and CSV exports.
- **AI Financial Assistant**:
  - *Q&A Chatbot*: Uses Gemini function calling restricted to predefined backend analytics functions (no raw SQL generation or made-up numbers).
  - *Natural Language Invoice Creator*: Parses plain text (e.g., *"Create an invoice for Rahul Sharma for website development worth Rs. 15000, due in 15 days"*) into a validated preview that only saves after you confirm.
  - *Monthly Business Insights*: Compares current vs. previous month revenue and collections using backend metrics.
  - *Payment Reminders*: Drafts Friendly, Professional, or Firm reminder emails with invoice number, due date, balance, and days overdue.
  - *Invoice Explainer*: Answers questions about line items, tax math, discounts, and payment terms for a selected invoice.
  - *Fallback*: If `GEMINI_API_KEY` is missing or the API hits a rate limit, features fall back to deterministic local summaries/parsers instead of crashing.
- **Settings**: Configure your business name, address, contact info, and GSTIN (used on PDF invoices), seed sample data, or enable login (`AUTH_REQUIRED=true`) for isolated user workspaces.

## Tech Stack

- **UI**: Streamlit, Plotly, Pandas
- **Backend & Validation**: Python 3.12, SQLAlchemy 2.0, Pydantic v2
- **Database**: SQLite
- **PDFs**: ReportLab
- **GenAI**: `google-genai` (official Google GenAI SDK)
- **Config & Tests**: `python-dotenv`, `pytest`

## Project Layout

```text
Invoice-Tracker/
├── .streamlit/config.toml            # Theme and Streamlit config
├── assets/styles.css                 # Custom CSS for cards, badges, and sidebar
├── backend/
│   ├── ai_service.py                 # Gemini tool calling, NL extraction, reminders, fallbacks
│   ├── analytics_service.py          # SQLite aggregations (monthly, quarterly, aging, MoM)
│   ├── auth_service.py               # PBKDF2 password hashing and user profile updates
│   ├── client_service.py             # Client CRUD and per-client billing summaries
│   ├── config.py                     # Reads .env settings
│   ├── database.py                   # SQLAlchemy engine, FK pragma, session context
│   ├── invoice_service.py            # Invoice CRUD, Decimal totals, overdue status checks
│   ├── models.py                     # SQLAlchemy ORM tables
│   ├── payment_service.py            # Payment recording, balance sync, and reversals
│   ├── pdf_service.py                # ReportLab PDF generator
│   ├── prompts.py                    # Prompt templates for Gemini features
│   └── schemas.py                    # Pydantic validation and AI output schemas
├── components/                       # Shared sidebar, KPI cards, Plotly charts, tables, auth UI
├── pages/
│   ├── 2_Invoices.py
│   ├── 3_Create_Invoice.py
│   ├── 4_Clients.py
│   ├── 5_Payments.py
│   ├── 6_Earnings_and_Analytics.py
│   ├── 7_AI_Financial_Assistant.py
│   └── 8_Settings.py
├── tests/                            # Unit, integration, and Streamlit AppTest suite
├── utils/
│   ├── formatters.py                 # Currency and date formatting helpers
│   ├── seed_data.py                  # Sample INR dataset loader (UI button or CLI)
│   └── validators.py                 # Pydantic error formatting
├── app.py                            # Main entry point (Dashboard)
├── .env.example
├── requirements.txt
└── README.md
```

## Database Schema

Tables are created automatically in SQLite (`data/smartinvoice.db`) on first launch via [backend/models.py](backend/models.py) with `PRAGMA foreign_keys=ON`:

- **`users`**: `id`, `email`, `full_name`, `business_name`, `business_address`, `business_email`, `business_phone`, `tax_id`, `default_currency`, `password_hash`, `is_active`, `created_at`
- **`clients`**: `id`, `user_id` (FK → `users.id`), `name`, `company`, `email`, `phone`, `address`, `tax_id` (optional GSTIN), `payment_terms_days`, `notes`, `created_at`, `updated_at`
- **`invoices`**: `id`, `user_id` (FK → `users.id`), `client_id` (FK → `clients.id`), `invoice_number` (unique per user), `status`, `issue_date`, `due_date`, `currency`, `subtotal`, `tax_rate`, `tax_amount`, `discount_amount`, `total_amount`, `amount_paid`, `notes`, `terms`, `created_at`, `updated_at`
- **`invoice_items`**: `id`, `invoice_id` (FK → `invoices.id`), `description`, `quantity`, `unit_price`, `line_total`
- **`payments`**: `id`, `user_id` (FK → `users.id`), `invoice_id` (FK → `invoices.id`), `amount`, `payment_date`, `payment_method`, `reference`, `notes`, `created_at`
- **`ai_interaction_logs`**: `id`, `user_id` (FK → `users.id`), `interaction_type`, `prompt`, `response`, `model_name`, `created_at`

## Setup & Running Locally

1. **Create and activate a virtual environment**

   Windows (PowerShell):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

   macOS / Linux:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

2. **Install packages**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**
   ```bash
   cp .env.example .env
   ```
   Open `.env` and add your Google Gemini API key:
   ```env
   GEMINI_API_KEY=your_gemini_api_key_here
   GEMINI_MODEL=gemini-2.5-flash
   DATABASE_URL=sqlite:///./data/smartinvoice.db
   DEFAULT_CURRENCY=INR
   DEFAULT_TAX_RATE=18.0
   AUTH_REQUIRED=false
   ```

4. **Start the app**
   ```bash
   streamlit run app.py
   ```

5. **Optional: seed sample data**
   If you want to explore with pre-populated INR clients, invoices, and payments right away:
   ```bash
   python -m utils.seed_data
   ```
   You can also trigger this from the Dashboard or Settings page when your workspace is empty.

## Screenshots

Run `streamlit run app.py` and capture screenshots of the following views for project documentation or reports:
- `Dashboard` (`app.py`) — KPI overview, monthly/client charts, and recent activity tables
- `Invoices` & `Create Invoice` — filterable invoice list, line-item builder, and exported PDF preview
- `Clients` & `Payments` — client billing history and partial payment tracking
- `Earnings & Analytics` — quarterly/monthly trends, AR aging, and CSV export buttons
- `AI Financial Assistant` — Q&A chat, natural-language invoice preview, insights, and reminders

## Running Tests

```bash
pytest -v
```

The test suite (`tests/`) covers invoice/tax/discount calculations, overdue transitions, multiple partial payments, transaction rollbacks, client delete protection, analytics aggregations, ReportLab PDF output, Gemini function calling and schema validation (with mocked SDK responses), and Streamlit `AppTest` checks across all 8 pages.
