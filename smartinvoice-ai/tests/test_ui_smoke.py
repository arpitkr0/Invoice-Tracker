"""Smoke tests verifying database initialization and all 8 Streamlit pages."""

from __future__ import annotations

from pathlib import Path
import pytest
from streamlit.testing.v1 import AppTest

from backend.database import create_db_engine, init_db

PROJECT_ROOT = Path(__file__).resolve().parent.parent

ALL_PAGES = [
    "app.py",
    "pages/2_Invoices.py",
    "pages/3_Create_Invoice.py",
    "pages/4_Clients.py",
    "pages/5_Payments.py",
    "pages/6_Earnings_and_Analytics.py",
    "pages/7_AI_Financial_Assistant.py",
    "pages/8_Settings.py",
]


def test_init_db_creates_tables(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'init_check.db').as_posix()}"
    eng = create_db_engine(db_url)
    init_db(eng)
    eng.dispose()
    assert (tmp_path / "init_check.db").exists()


@pytest.mark.parametrize("relative_path", ALL_PAGES)
def test_streamlit_page_renders_without_exception(relative_path: str, tmp_path, monkeypatch):
    db_file = tmp_path / "ui_smoke.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("DEFAULT_CURRENCY", "INR")

    from backend import database

    eng = database.configure_engine(f"sqlite:///{db_file.as_posix()}")
    database.init_db(eng)

    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=15)
    at.run()
    assert not at.exception, f"app.py raised exception: {at.exception}"

    if relative_path != "app.py":
        at.switch_page(relative_path)
        at.run()
        assert not at.exception, f"{relative_path} raised exception: {at.exception}"

    eng.dispose()


def test_populated_pages_render_charts_and_tables(tmp_path, monkeypatch):
    from backend.auth_service import get_or_create_default_user
    from backend import database
    from utils.seed_data import seed_sample_workspace_data

    db_file = tmp_path / "ui_populated.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("DEFAULT_CURRENCY", "INR")

    eng = database.configure_engine(f"sqlite:///{db_file.as_posix()}")
    database.init_db(eng)
    with database.get_db() as db:
        user = get_or_create_default_user(db)
        assert user.default_currency == "INR"
        seed_sample_workspace_data(db, user.id)

    for page in ALL_PAGES:
        at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=15)
        at.run()
        assert not at.exception, f"Populated app.py raised exception: {at.exception}"
        if page != "app.py":
            at.switch_page(page)
            at.run()
            assert not at.exception, f"Populated {page} raised exception: {at.exception}"

    eng.dispose()


def test_create_invoice_page_persists_to_sqlite(tmp_path, monkeypatch):
    from backend.auth_service import get_or_create_default_user
    from backend.client_service import create_client
    from backend.invoice_service import list_invoices
    from backend.schemas import ClientCreate
    from backend import database

    db_file = tmp_path / "ui_create_invoice.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("AUTH_REQUIRED", "false")
    monkeypatch.setenv("DEFAULT_CURRENCY", "INR")

    eng = database.configure_engine(f"sqlite:///{db_file.as_posix()}")
    database.init_db(eng)
    with database.get_db() as db:
        user = get_or_create_default_user(db)
        create_client(db, user.id, ClientCreate(name="UI Test Client", email="ui@client.in"))

    at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=15)
    at.run()
    at.switch_page("pages/3_Create_Invoice.py")
    at.run()
    assert not at.exception

    create_btn = next(b for b in at.button if b.label == "Create Invoice")
    create_btn.click()
    at.run()
    assert not at.exception
    assert len(at.success) >= 1

    with database.get_db() as db:
        created = list_invoices(db, user.id)
    assert len(created) == 1
    assert created[0].currency == "INR"
    assert float(created[0].subtotal) == 25000.0
    assert float(created[0].tax_amount) == 4500.0
    assert float(created[0].total_amount) == 29500.0

    eng.dispose()


def test_data_persists_across_app_restart_and_seed_cli(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from decimal import Decimal
    from backend import database
    from backend.auth_service import get_or_create_default_user
    from backend.client_service import create_client, list_clients
    from backend.invoice_service import create_invoice, list_invoices
    from backend.payment_service import record_payment
    from backend.schemas import ClientCreate, InvoiceCreate, InvoiceItemCreate, PaymentCreate, PaymentMethod
    from utils.seed_data import run_seed_cli

    db_file = tmp_path / "restart_persist.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    # Session 1: create records and dispose engine (simulating Streamlit shutdown)
    eng1 = database.configure_engine(db_url)
    database.init_db(eng1)
    with database.get_db() as db:
        u1 = get_or_create_default_user(db)
        c1 = create_client(db, u1.id, ClientCreate(name="Persistent Client", email="persist@test.in"))
        inv1 = create_invoice(
            db,
            u1.id,
            InvoiceCreate(
                client_id=c1.id,
                issue_date=date.today(),
                due_date=date.today() + timedelta(days=10),
                items=[InvoiceItemCreate(description="Service", quantity=Decimal("1"), unit_price=Decimal("5000"))],
            ),
        )
        record_payment(
            db,
            u1.id,
            PaymentCreate(
                invoice_id=inv1.id,
                amount=Decimal("2000"),
                payment_date=date.today(),
                payment_method=PaymentMethod.UPI,
            ),
        )
        uid = u1.id
    eng1.dispose()

    # Session 2: fresh engine (simulating Streamlit restart)
    eng2 = database.configure_engine(db_url)
    database.init_db(eng2)
    with database.get_db() as db:
        clients = list_clients(db, uid)
        invoices = list_invoices(db, uid)
        assert len(clients) == 1
        assert clients[0].name == "Persistent Client"
        assert len(invoices) == 1
        assert invoices[0].status == "partial"
        assert float(invoices[0].amount_paid) == 2000.0
    eng2.dispose()

    # Explicit seed CLI test on a fresh DB
    seed_db = tmp_path / "cli_seed.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{seed_db.as_posix()}")
    eng3 = database.configure_engine(f"sqlite:///{seed_db.as_posix()}")
    run_seed_cli()
    with database.get_db() as db:
        u_seed = get_or_create_default_user(db)
        assert len(list_clients(db, u_seed.id)) == 5
        assert len(list_invoices(db, u_seed.id)) >= 6
    eng3.dispose()
