"""Test fixtures.

Tests run against the real PostgreSQL `ledger_test` database (constitution IV).
Because audit_log is append-only (TRUNCATE/DELETE are blocked by triggers), each test runs
inside an outer transaction that is rolled back at teardown instead of truncating tables.
"""

from collections.abc import Iterator
from contextlib import contextmanager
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


def make_user(db: Session, roles: list[str], phone: str, name: str = "Test User"):
    from app.services.users import create_user_by_operator

    return create_user_by_operator(
        db, full_name=name, phone=phone, password=DEFAULT_PASSWORD, roles=roles
    )


def user_headers(client: TestClient, db: Session, roles: list[str], phone: str):
    """Create a user with `roles` and return (user, auth headers)."""
    user = make_user(db, roles, phone)
    return user, bearer(login_token(client, phone))


def admin_headers(client: TestClient, db: Session, phone: str = "0754000111"):
    return user_headers(client, db, ["platform_admin"], phone)[1]


def create_account(
    client: TestClient,
    headers: dict[str, str],
    code: str,
    type_: str = "asset",
    owner=None,
    name: str | None = None,
) -> dict:
    body = {"code": code, "name": name or f"Account {code}", "type": type_}
    if owner is not None:
        body["owner_user_id"] = str(owner)
    r = client.post("/ledger/accounts", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


# ---- payments helpers (Phase 003) ----------------------------------------------------------


def make_tenant(db: Session, phone: str = "0712345123", name: str = "Amina Juma"):
    return make_user(db, ["tenant"], phone, name)


def mock_payload(**overrides) -> dict:
    payload = {
        "transaction_id": "MM-0001",
        "reference": "900000000001",
        "amount": 250000,
        "currency": "TZS",
        "msisdn": "255712345123",
        "paid_at": "2026-12-15T09:30:00Z",
    }
    payload.update(overrides)
    return {k: v for k, v in payload.items() if v is not ...}


def signed_webhook(client: TestClient, payload: dict, *, signature: str | None = None):
    """POST a mock-provider notification signed with the configured secret."""
    from app.adapters.payments import get_mock_provider

    raw, headers = get_mock_provider().build(payload)
    if signature is not None:
        headers = {"X-Mock-Signature": signature} if signature else {}
    headers["Content-Type"] = "application/json"
    return client.post("/payments/webhooks/mock", content=raw, headers=headers)


# ---- rent-to-own helpers (Phase 004) -------------------------------------------------------


def make_landlord(db: Session, phone: str = "0754222333", name: str = "Baraka Mushi"):
    return make_user(db, ["landlord"], phone, name)


def make_agreement(
    db: Session,
    tenant,
    landlord,
    *,
    price: int = 60_000_000,
    rent: int = 200_000,
    start=None,
    label: str = "Kigamboni plot 12, house B",
    grace_days: int = 7,
    late_fee_bps: int = 0,
    default_after_months: int = 3,
):
    """Create an agreement through the service, as an operator. `start` defaults to today (Dar).

    The late fee defaults to 0% here (not the production 5%) so that phase 004 scenarios keep
    their expectations; phase 005 tests set it explicitly (005 research R9).
    """
    from datetime import UTC, datetime

    from app.domain.rto import dar_date
    from app.services import rto as rto_service

    return rto_service.create_agreement(
        db,
        tenant=tenant,
        landlord=landlord,
        property_label=label,
        purchase_price=price,
        monthly_rent=rent,
        start_date=start or dar_date(datetime.now(UTC)),
        actor_type="operator",
        actor_id=None,
        grace_days=grace_days,
        late_fee_bps=late_fee_bps,
        default_after_months=default_after_months,
    )


def issue_number(db: Session, tenant) -> str:
    from app.services import payments as payments_service

    control, _ = payments_service.issue_control_number(
        db, tenant=tenant, actor_type="operator", actor_id=None
    )
    return control.number


def simulate(client: TestClient, number: str, amount: int, txn_id: str) -> dict:
    """Send a signed mock notification paying `amount` against control number `number`."""
    r = signed_webhook(client, mock_payload(transaction_id=txn_id, reference=number, amount=amount))
    assert r.status_code == 200, r.text
    return r.json()


# ---- missed-payment helpers (Phase 005) ----------------------------------------------------


def dar(y: int, m: int, d: int, hh: int = 12, mm: int = 0):
    """A timezone-aware moment on the Dar es Salaam clock."""
    from datetime import datetime

    from app.domain.rto import DAR

    return datetime(y, m, d, hh, mm, tzinfo=DAR)


def pay_at(db: Session, number: str, amount: int, txn_id: str, when) -> dict:
    """Simulate a payment received at `when` (in the past) through the real intake path."""
    from app.adapters.payments import get_mock_provider
    from app.services import payments as payments_service

    result = payments_service.simulate(
        db,
        get_mock_provider(),
        enabled=True,
        control_number=number,
        amount=amount,
        txn_id=txn_id,
        received_at=when,
    )
    return {"event_id": result.event.id, "outcome": result.outcome.value}


def trial_balance_ok(db: Session) -> bool:
    from app.services import ledger as ledger_service

    _, debits, credits = ledger_service.trial_balance(db)
    return debits == credits


# ---- co-buying helpers (Phase 006) ---------------------------------------------------------


def make_co_buyer(db: Session, agreement, phone: str, name: str = "Juma Ali"):
    """Create a tenant and add them to `agreement` as a co-buyer, as an operator."""
    from app.services import rto as rto_service

    person = make_tenant(db, phone, name)
    rto_service.add_co_buyer(
        db, agreement_id=agreement.id, user=person, actor_type="operator", actor_id=None
    )
    return person


@contextmanager
def scratch_database(revision: str = "head") -> Iterator[tuple[Engine, Config]]:
    """A throwaway database migrated to `revision`, for tests that need real commits."""
    import uuid

    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    url = make_url(get_settings().test_database_url)
    name = f"rto_scratch_{uuid.uuid4().hex[:10]}"
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    scratch_url = url.set(database=name)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["dburl"] = scratch_url.render_as_string(hide_password=False)
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, revision)
    eng = create_engine(scratch_url)
    try:
        yield eng, cfg
    finally:
        eng.dispose()
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin_engine.dispose()


# ---- chama helpers (Phase 007) -------------------------------------------------------------


def make_chama(
    db: Session, admins: int = 3, quorum: int = 2, name: str = "Kibaha Land Group", seed: int = 0
):
    """Create chama_admin users (distinct phones per `seed`) and a Chama they run.

    Returns (chama, admin_users)."""
    from app.services import chama as chama_service

    users = [
        make_user(db, ["chama_admin"], f"07560{seed:02d}{i:03d}", f"Admin{i} Mjumbe")
        for i in range(admins)
    ]
    chama = chama_service.create_chama(
        db, name=name, admins=users, quorum=quorum, actor_type="operator", actor_id=None
    )
    return chama, users


def make_chama_member(
    db: Session, chama, phone: str, name: str = "Mwajuma Said", roles=("chama_member",)
):
    """Create a member and add them to `chama` as an operator. Returns (user, control number)."""
    from app.services import chama as chama_service

    person = make_user(db, list(roles), phone, name)
    _, control = chama_service.add_member(
        db, chama_id=chama.id, user=person, actor_type="operator", actor_id=None
    )
    return person, control


def make_payee(
    db: Session,
    verified: bool = True,
    name: str = "Mzee Salum Land Sales",
    destination: str = "0713000123",
    kind: str = "land_seller",
    destination_kind: str = "mobile_money",
):
    from app.services import chama as chama_service

    payee = chama_service.add_payee(
        db,
        name=name,
        kind=kind,
        destination_kind=destination_kind,
        destination=destination,
        actor_type="operator",
        actor_id=None,
    )
    if verified:
        payee = chama_service.verify_payee(
            db, payee_id=payee.id, actor_type="operator", actor_id=None
        )
    return payee


def fund_chama(client: TestClient, number: str, amount: int, txn: str) -> dict:
    """Pay `amount` into a Chama through the real webhook path (member's Chama number)."""
    return simulate(client, number, amount, txn)


def headers_for(client: TestClient, user) -> dict[str, str]:
    return bearer(login_token(client, user.phone_e164))


@pytest.fixture
def sms():
    """The mock SMS sender with an empty outbox."""
    from app.adapters import sms as sms_adapter

    sms_adapter.clear()
    yield sms_adapter.get_sms_sender()
    sms_adapter.clear()


def last_code(sender, user) -> str:
    """The latest one-time code texted to `user` (from the mock outbox)."""
    import re

    message = sender.messages(str(user.id))[0].message
    match = re.search(r"code (\d{6})", message)
    assert match is not None, message
    return match.group(1)
