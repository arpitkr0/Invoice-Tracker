"""Shared pytest fixtures using an isolated temporary SQLite database."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from backend.auth_service import register_user
from backend.database import Base
from backend.schemas import UserCreate


@pytest.fixture()
def db_session(tmp_path) -> Session:
    """Create a fresh SQLite database for each test function."""
    db_file = tmp_path / "test_smartinvoice.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(Engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    import backend.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    session = TestingSession()
    try:
        yield session
        session.commit()
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def user_a(db_session: Session):
    """Primary test user."""
    user = register_user(
        db_session,
        UserCreate(
            email="alice@studio.io",
            full_name="Alice Mercer",
            password="Password123!",
            business_name="Mercer Digital",
            default_currency="USD",
        ),
    )
    db_session.commit()
    return user


@pytest.fixture()
def user_b(db_session: Session):
    """Secondary test user to verify strict data isolation."""
    user = register_user(
        db_session,
        UserCreate(
            email="bob@agency.io",
            full_name="Bob Vance",
            password="Password123!",
            business_name="Vance Consulting",
            default_currency="EUR",
        ),
    )
    db_session.commit()
    return user
