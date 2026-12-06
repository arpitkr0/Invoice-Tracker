# SmartInvoice AI – Intelligent Invoice Management and Financial Analytics System

SmartInvoice AI is a production-structured SaaS web application built for freelancers, small businesses, and service providers to create professional PDF invoices, manage clients and billing histories, track partial/full/overdue payments, analyze monthly and quarterly financial performance, and consult an AI financial assistant powered by Google Gemini.

---

## Project Overview

Managing invoices across spreadsheets and manual documents often leads to missed follow-ups, inaccurate tax/discount calculations, and poor cash-flow visibility. **SmartInvoice AI** unifies deterministic SQLite + SQLAlchemy financial accounting with controlled Google Gemini GenAI capabilities:
- All totals, taxes, discounts, balances, and revenue analytics are computed deterministically in Python/SQLite (never delegated to an LLM).
- All AI assistant queries use a controlled, whitelisted tool/function-calling layer over real SQLite data with graceful deterministic fallbacks if the Gemini API is unavailable or rate-limited.
- Indian Rupees (`₹` / `INR`) is configured as the default workspace currency (with multi-currency support per invoice and profile).

---

## Features

1. **SaaS Financial Dashboard (`Dashboard`)**:
   - 6 real-time KPI cards: **Total Revenue**, **Amount Received**, **Pending Payments**, **Overdue Amount**, **Total Invoices**, and **Total Clients**.
   - Interactive Plotly visualizations: Monthly Earnings Line Chart, Paid vs. Unpaid Balance Donut Chart, Monthly Invoice Generation Bar Chart, and Top 5 Clients by Revenue.
   - Recent Activity panels for recently created invoices, recently received payments, and upcoming payment deadlines.
2. **Complete Invoice Lifecycle (`Invoices` & `Create Invoice`)**:
   - Auto-generated sequential invoice numbers (`INV-YYYY-XXXX`), dynamic multi-row line items, automatic tax & discount math, and status management (`Draft`, `Unpaid`, `Partial`, `Paid`, `Overdue`, `Cancelled`).
   - Search and filter by **Client**, **Issue Date Range**, and **Payment Status**.
   - Edit protection that preserves payment history and prevents currency changes after payments are recorded.
   - Confirmation-guarded deletion and **ReportLab PDF invoice generation** with business details, client details, itemized table, tax/discount breakdown, payment history, and payment instructions.
3. **Client Management (`Clients`)**:
   - Full CRUD with optional **GSTIN / Tax ID**, billing address, and payment terms.
   - Safe deletion guard blocking deletion when linked invoices exist.
   - Per-client billing summary (Total Billed, Total Received, Outstanding Balance, Invoices, and Payments).
4. **Payment Tracking & Reconciliation (`Payments`)**:
   - Supports multiple partial payments per invoice across **Cash**, **UPI**, **Bank Transfer**, **Card**, and **Other**.
   - Enforces overpayment prevention, automatic status recalculation (`Unpaid` → `Partial` → `Paid` / `Overdue`), and explicit audit-confirmed payment reversals inside SQLite transactions.
5. **Earnings & Analytics (`Earnings & Analytics`)**:
   - Custom date presets & date range filters (`From Date` / `To Date`).
   - **Total Invoiced**, **Total Collected**, **Total Outstanding**, **Collection Rate**, **Average Invoice Value**, **Monthly & Quarterly Revenue Trends**, **Overdue Statistics**, **AR Aging Buckets**, **Client-wise Revenue**, and **CSV Exports** (Invoices, Payments, Client Revenue).
6. **Google Gemini AI Features (`AI Financial Assistant`)**:
   - **AI Financial Assistant**: Controlled function-calling chatbot over whitelisted SQLite analytics tools.
   - **Natural Language Invoice Creator**: Extracts structured JSON (validated by Pydantic), computes totals deterministically, and requires explicit user confirmation before saving.
   - **Monthly Business Insights**: Month-over-month current vs. previous comparison, collection efficiency, overdue trends, and client concentration.
   - **Payment Reminder Generator**: Generates **Friendly**, **Professional**, and **Firm** email reminders with 1-click copy.
   - **AI Invoice Explainer**: Answers questions about line items, tax/discount math, payment history, and terms.
7. **Workspace Settings & Multi-User Isolation (`Settings`)**:
   - Business billing profile (rendered on exported PDFs), PBKDF2-SHA256 authentication support (`AUTH_REQUIRED=true`), and explicit sample data seeding.

---

## Architecture

```text
smartinvoice-ai/
├── .streamlit/
│   └── config.toml                     # Light navy/white/blue theme config
├── app.py                              # 1. Dashboard entry point
├── pages/
│   ├── 2_Invoices.py                   # 2. Invoices (search, filter, view, edit, PDF, delete)
│   ├── 3_Create_Invoice.py             # 3. Create Invoice (live itemized calculator)
│   ├── 4_Clients.py                    # 4. Clients (CRUD, GSTIN, billing history)
│   ├── 5_Payments.py                   # 5. Payments (partial/full payments & ledger)
│   ├── 6_Earnings_and_Analytics.py     # 6. Earnings & Analytics (monthly/quarterly, CSV)
│   ├── 7_AI_Financial_Assistant.py     # 7. AI Financial Assistant (5 GenAI features)
│   └── 8_Settings.py                   # 8. Settings (business profile, status & accounts)
├── components/
│   ├── auth_ui.py                      # Sign-in / Sign-up gate
│   ├── charts.py                       # Plotly financial chart builders
│   ├── kpi_cards.py                    # SaaS KPI card grid
│   ├── sidebar.py                      # Bootstrap, CSS injection & 8-page sidebar
│   └── tables.py                       # DataFrame display formatters
├── backend/
│   ├── ai_service.py                   # Google Gemini SDK + controlled tool calling + fallbacks
│   ├── analytics_service.py            # Real-time SQLite financial aggregations
│   ├── auth_service.py                 # PBKDF2 hashing & user isolation
│   ├── client_service.py               # Client CRUD & billing summary
│   ├── config.py                       # python-dotenv environment configuration
│   ├── database.py                     # SQLAlchemy engine, PRAGMA FK, transactions
│   ├── invoice_service.py              # Invoice CRUD, Decimal math & overdue sync
│   ├── models.py                       # SQLAlchemy 2.0 ORM models
│   ├── payment_service.py              # Transactional payment recording & reconciliation
│   ├── pdf_service.py                  # ReportLab PDF invoice generator
│   ├── prompts.py                      # Reusable GenAI prompt templates
│   └── schemas.py                      # Pydantic v2 validation & AI output schemas
├── utils/
│   ├── formatters.py                   # Currency (₹), date & badge formatters
│   ├── seed_data.py                    # Explicit sample data seeder (UI + CLI)
│   └── validators.py                   # Validation error formatting helpers
├── assets/
│   └── styles.css                      # Custom SaaS styling
├── tests/                              # Automated pytest unit, integration & UI tests
├── .env.example
├── requirements.txt
└── README.md
```

---

## Technology Stack

- **Frontend**: Streamlit (`1.68+`)
- **Backend**: Python (`3.12+`)
- **Database & ORM**: SQLite + SQLAlchemy `2.0+`
- **Data Validation**: Pydantic `v2`
- **GenAI**: Google Gemini API (`google-genai` official Python SDK)
- **PDF Generation**: ReportLab
- **Charts & Data**: Plotly & Pandas
- **Configuration**: `python-dotenv`
- **Testing**: `pytest` & `streamlit.testing.v1.AppTest`

---

## Database Schema

All tables are defined via SQLAlchemy ORM in [backend/models.py](file:///c:/Users/arpit/Desktop/Invoice-Tracker/smartinvoice-ai/backend/models.py) with SQLite `PRAGMA foreign_keys=ON`:

1. **`users`**
   - `id` (PK), `email` (unique, indexed), `full_name`, `business_name`, `business_address`, `business_email`, `business_phone`, `tax_id`, `default_currency` (default `INR`), `password_hash`, `is_active`, `created_at`
2. **`clients`**
   - `id` (PK), `user_id` (FK → `users.id`, `CASCADE`), `name`, `company`, `email`, `phone`, `address`, `tax_id` (optional GSTIN), `payment_terms_days`, `notes`, `created_at`, `updated_at`
3. **`invoices`**
   - `id` (PK), `user_id` (FK → `users.id`, `CASCADE`), `client_id` (FK → `clients.id`, `RESTRICT`), `invoice_number` (unique per `user_id`), `status` (`draft | unpaid | partial | paid | overdue | cancelled`), `issue_date`, `due_date`, `currency`, `subtotal`, `tax_rate`, `tax_amount`, `discount_amount`, `total_amount`, `amount_paid`, `notes`, `terms`, `created_at`, `updated_at`
4. **`invoice_items`**
   - `id` (PK), `invoice_id` (FK → `invoices.id`, `CASCADE`), `description`, `quantity`, `unit_price`, `line_total`
5. **`payments`**
   - `id` (PK), `user_id` (FK → `users.id`, `CASCADE`), `invoice_id` (FK → `invoices.id`, `CASCADE`), `amount`, `payment_date`, `payment_method` (`cash | upi | bank_transfer | card | other`), `reference`, `notes`, `created_at`
6. **`ai_interaction_logs`**
   - `id` (PK), `user_id` (FK → `users.id`, `CASCADE`), `interaction_type`, `prompt`, `response`, `model_name`, `created_at`

---

## Installation Instructions

### 1. Navigate to the project directory
```bash
cd smartinvoice-ai
```

### 2. Create and activate a virtual environment
**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -r requirements.txt
```

---

## Environment Variable Setup

Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

Edit `.env` with your configuration:
```env
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-2.5-flash
DATABASE_URL=sqlite:///./data/smartinvoice.db
APP_NAME=SmartInvoice AI
DEFAULT_CURRENCY=INR
DEFAULT_TAX_RATE=18.0
AUTH_REQUIRED=false
```
> **Security:** `.env` is ignored by Git. Never hardcode API keys or expose them in frontend code.

---

## Running Instructions

### Start the Streamlit Application
```bash
streamlit run app.py
```
The SQLite database (`data/smartinvoice.db`) is automatically initialized on startup.

### Optional: Seed Sample Workspace Data via CLI
To populate realistic `INR` sample clients, invoices (paid, partial, unpaid, overdue, draft), and payments into SQLite:
```bash
python -m utils.seed_data
```
*(You can also click **"Load Sample Workspace Data"** on the Dashboard or Settings page when the workspace is empty.)*

---

## Screenshots

*(Add screenshots to `assets/screenshots/` after running the app locally if desired for your semester report.)*

| Screen | What It Showcases |
|---|---|
| **Dashboard (`app.py`)** | 6 KPI cards in `₹`, Monthly Earnings line chart, Paid vs. Unpaid donut, Monthly Invoice Generation bar, Top 5 Clients, and Recent Activity panels |
| **Invoices (`pages/2_Invoices.py`)** | Search & Client/Date/Status filters, invoice inspector with payment history, edit protection, and ReportLab PDF download |
| **Create Invoice (`pages/3_Create_Invoice.py`)** | Auto invoice numbering, dynamic line items table, live GST/discount/total calculation |
| **Clients & Payments (`pages/4_Clients.py`, `pages/5_Payments.py`)** | Client directory with GSTIN, billing summary, multiple partial payment recording, and audit-confirmed ledger |
| **Earnings & Analytics (`pages/6_Earnings_and_Analytics.py`)** | Custom date filters, Monthly & Quarterly revenue trends, AR aging, overdue metrics, and CSV exports |
| **AI Financial Assistant (`pages/7_AI_Financial_Assistant.py`)** | Function-calling Q&A chatbot, NL Invoice Creator with preview confirmation, Monthly Business Insights, Reminder Generator, and Invoice Explainer |

---

## Testing Instructions

Run the complete automated test suite:
```bash
pytest -v
```

Test coverage includes:
- `tests/test_invoice_service.py`: Line-item math, tax & discount calculations, creation/deletion, filtering, overdue status transitions, and payment-history preservation on edits.
- `tests/test_payment_service.py`: Multiple partial payments, Cash/UPI/Bank Transfer/Card/Other methods, overpayment rejection, overdue transitions, silent-delete guard, and SQLite transaction rollbacks.
- `tests/test_client_service.py`: Client CRUD, GSTIN handling, safe deletion guard, user isolation, and billing summaries.
- `tests/test_analytics_service.py`: Monthly & quarterly revenue, overdue statistics, date-range filtering, aging buckets, and real SQLite aggregations.
- `tests/test_pdf_service.py`: ReportLab PDF generation with special XML characters, tax/discount breakdown, payment history, and payment instructions.
- `tests/test_ai_service.py`: Controlled two-turn function calling, whitelisted tool validation, NL invoice extraction & no-autosave check, monthly insights, reminder tones, invoice explanation, and rate-limit/missing-key fallbacks.
- `tests/test_ui_smoke.py`: Persistence across separate SQLite engine restarts and Streamlit `AppTest` verification of all 8 pages.
