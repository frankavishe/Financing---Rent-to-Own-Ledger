"""Test fixtures.

Tests run against the real PostgreSQL `ledger_test` database (constitution IV).
Because audit_log is append-only (TRUNCATE/DELETE are blocked by triggers), each test runs
inside an outer transaction that is rolled back at teardown instead of truncating tables.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db
from app.main import create_app

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    url = get_settings().test_database_url
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["dburl"] = url
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")  # proves migrations apply cleanly
    eng = create_engine(url)
    yield eng
    eng.dispose()


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    conn = engine.connect()
    outer = conn.begin()
    try:
        yield conn
    finally:
        outer.rollback()
        conn.close()


@pytest.fixture
def db(connection: Connection) -> Iterator[Session]:
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
        autoflush=False,
        expire_on_commit=False,
    )
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client(db: Session) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app) as c:
        yield c


# ---- helpers -------------------------------------------------------------------------------

DEFAULT_PASSWORD = "password123"


def register(client: TestClient, phone: str = "0712345678", role: str = "tenant", **kw):
    body = {
        "full_name": kw.get("full_name", "Amina Juma"),
        "phone": phone,
        "password": kw.get("password", DEFAULT_PASSWORD),
        "role": role,
    }
    return client.post("/auth/register", json=body)


def login_token(client: TestClient, phone: str = "0712345678", password: str = DEFAULT_PASSWORD):
    r = client.post("/auth/login", json={"phone": phone, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
