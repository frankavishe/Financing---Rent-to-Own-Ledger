"""US2: every credited payment for a tenant with an active agreement is split rent-first."""

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.adapters.payments import get_mock_provider
from app.core.config import get_settings
from app.db.session import get_db
from app.domain.rto import dar_date, months_due
from app.main import create_app
from app.models import AuditLog, JournalEntry, PaymentEvent, RtoSplit
from app.services import ledger as ledger_service
from app.services import payments as payments_service
from app.services import rto as rto_service
from tests.conftest import (
    BACKEND_DIR,
    admin_headers,
    issue_number,
    make_agreement,
    make_landlord,
    make_tenant,
    mock_payload,
    signed_webhook,
    simulate,
)

TENANT_PHONE = "0712345123"


@pytest.fixture
def tenant(db: Session):
    return make_tenant(db, TENANT_PHONE)


@pytest.fixture
def landlord(db: Session):
    return make_landlord(db)


@pytest.fixture
def number(db: Session, tenant) -> str:
    return issue_number(db, tenant)


def _today():
    return dar_date(datetime.now(UTC))


def _lines(db: Session, entry_no: int) -> set[tuple[str, str, int]]:
    entry = ledger_service.get_entry_by_no(db, entry_no)
    assert entry is not None
    return {(p.account.code, p.side, p.amount) for p in entry.postings}


def _codes(agreement) -> tuple[str, str, str]:
    return (
        f"2100-{agreement.tenant_user_id.hex[:12]}",
        agreement.rent_payable_account.code,
        agreement.escrow_account.code,
    )


def _audit(db: Session, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def _count(db: Session, model) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


# ---- acceptance scenarios ------------------------------------------------------------------


def test_payment_splits_rent_then_equity(
    client: TestClient, db: Session, tenant, landlord, number
) -> None:
    """Scenario 1: 500,000 with 200,000 owed -> one entry, 200,000 rent / 300,000 equity."""
    agreement = make_agreement(db, tenant, landlord)
    r = simulate(client, number, 500_000, "MM-1")
    assert r["split_entry_no"] is not None
    receipts, rent, escrow = _codes(agreement)
    assert _lines(db, r["split_entry_no"]) == {
        (receipts, "D", 500_000),
        (rent, "C", 200_000),
        (escrow, "C", 300_000),
    }
    entry = ledger_service.get_entry_by_no(db, r["split_entry_no"])
    assert entry.source_type == "rto_split"
    assert entry.source_ref == f"split:{r['event_id']}"
    assert entry.actor_type == "system"
    [audit] = _audit(db, "rto.split_posted")
    assert audit.details["rent"] == 200_000 and audit.details["equity"] == 300_000

    # Scenario 2: a second payment in the same month goes all to equity.
    r2 = simulate(client, number, 100_000, "MM-2")
    assert _lines(db, r2["split_entry_no"]) == {(receipts, "D", 100_000), (escrow, "C", 100_000)}
    f = rto_service.agreement_figures(db, agreement)
    assert (f.equity, f.rent_applied, f.rent_owed_now, f.unapplied_credit) == (
        400_000,
        200_000,
        0,
        0,
    )


def test_small_payment_is_all_rent(
    client: TestClient, db: Session, tenant, landlord, number
) -> None:
    """Scenario 3: 150,000 -> all rent, 50,000 still owed."""
    agreement = make_agreement(db, tenant, landlord)
    r = simulate(client, number, 150_000, "MM-1")
    receipts, rent, _ = _codes(agreement)
    assert _lines(db, r["split_entry_no"]) == {(receipts, "D", 150_000), (rent, "C", 150_000)}
    assert rto_service.agreement_figures(db, agreement).rent_owed_now == 50_000


def test_two_months_due(client: TestClient, db: Session, tenant, landlord, number) -> None:
    """Scenario 4: two months due and 500,000 -> 400,000 rent / 100,000 equity."""
    start = _today() - timedelta(days=32)
    assert months_due(start, _today()) == 2
    agreement = make_agreement(db, tenant, landlord, start=start)
    r = simulate(client, number, 500_000, "MM-1")
    receipts, rent, escrow = _codes(agreement)
    assert _lines(db, r["split_entry_no"]) == {
        (receipts, "D", 500_000),
        (rent, "C", 400_000),
        (escrow, "C", 100_000),
    }


def test_suspense_allocation_is_split(client: TestClient, db: Session, tenant, landlord) -> None:
    """Scenario 5: allocating a suspense payment splits it, with the admin as actor."""
    admin = admin_headers(client, db)
    agreement = make_agreement(db, tenant, landlord)
    s = signed_webhook(client, mock_payload(transaction_id="MM-S", reference="x", amount=80_000))
    assert s.json()["outcome"] == "suspense" and s.json()["split_entry_no"] is None
    r = client.post(
        f"/payments/events/{s.json()['event_id']}/allocate",
        json={"tenant_phone": TENANT_PHONE, "note": "Payer called"},
        headers=admin,
    )
    assert r.status_code == 201, r.text
    out = r.json()
    receipts, rent, _ = _codes(agreement)
    assert _lines(db, out["split_entry_no"]) == {(receipts, "D", 80_000), (rent, "C", 80_000)}
    entry = ledger_service.get_entry_by_no(db, out["split_entry_no"])
    assert entry.actor_type == "user" and entry.actor_id is not None


def test_replayed_webhook_splits_once(
    client: TestClient, db: Session, tenant, landlord, number
) -> None:
    """Scenario 6 / SC-002: the same webhook 10 times -> one receipt, one split."""
    make_agreement(db, tenant, landlord)
    results = [simulate(client, number, 500_000, "MM-R") for _ in range(10)]
    assert len({r["split_entry_no"] for r in results}) == 1
    assert all(r["duplicate"] for r in results[1:])
    assert _count(db, RtoSplit) == 1
    assert _count(db, PaymentEvent) == 1


def test_no_agreement_no_split(client: TestClient, db: Session, tenant, number) -> None:
    """Scenario 7: without an agreement the money stays in receipts."""
    r = simulate(client, number, 300_000, "MM-1")
    assert r["split_entry_no"] is None
    assert _count(db, RtoSplit) == 0
    receipts = ledger_service.get_account_by_code(db, f"2100-{tenant.id.hex[:12]}")
    assert ledger_service.balances_for(db, [receipts])[receipts.id] == 300_000


# ---- edge cases ----------------------------------------------------------------------------


def test_escrow_full_leaves_rest_unapplied(
    client: TestClient, db: Session, tenant, landlord, number
) -> None:
    agreement = make_agreement(db, tenant, landlord, price=1_000_000, rent=200_000)
    r = simulate(client, number, 1_500_000, "MM-1")
    receipts, rent, escrow = _codes(agreement)
    assert _lines(db, r["split_entry_no"]) == {
        (receipts, "D", 1_200_000),
        (rent, "C", 200_000),
        (escrow, "C", 1_000_000),
    }
    f = rto_service.agreement_figures(db, agreement)
    assert (f.equity, f.unapplied_credit, str(f.ownership_pct)) == (1_000_000, 300_000, "100.00")

    skipped = simulate(client, number, 50_000, "MM-2")  # nothing owed, escrow full
    assert skipped["split_entry_no"] is None
    [audit] = _audit(db, "rto.split_skipped")
    assert audit.details["reason"] == "nothing_owed_and_escrow_full"
    assert audit.details["source_amount"] == 50_000
    assert _count(db, RtoSplit) == 1


def test_payment_before_start_is_all_equity(
    client: TestClient, db: Session, tenant, landlord, number
) -> None:
    agreement = make_agreement(db, tenant, landlord, start=_today() + timedelta(days=10))
    r = simulate(client, number, 250_000, "MM-1")
    receipts, _, escrow = _codes(agreement)
    assert _lines(db, r["split_entry_no"]) == {(receipts, "D", 250_000), (escrow, "C", 250_000)}


def test_trial_balance_stays_balanced(
    client: TestClient, db: Session, tenant, landlord, number
) -> None:
    """SC-003 after a mixed sequence of matched, suspense and allocated payments."""
    admin = admin_headers(client, db)
    make_agreement(db, tenant, landlord, price=1_000_000, rent=200_000)
    for i, amount in enumerate((150_000, 500_000, 900_000, 20_000)):
        simulate(client, number, amount, f"MM-{i}")
    s = signed_webhook(client, mock_payload(transaction_id="MM-S", reference="x", amount=70_000))
    client.post(
        f"/payments/events/{s.json()['event_id']}/allocate",
        json={"tenant_phone": TENANT_PHONE, "note": "Payer called"},
        headers=admin,
    )
    tb = client.get("/ledger/trial-balance", headers=admin).json()
    assert tb["balanced"] is True
    assert tb["total_debits"] == tb["total_credits"]


def test_split_failure_rolls_back_receipt(
    db: Session, tenant, landlord, number, monkeypatch
) -> None:
    """A failing split must not leave the receipt (or the event) behind: webhook -> 500."""
    make_agreement(db, tenant, landlord)

    def boom(*args, **kwargs):
        raise RuntimeError("split failed")

    monkeypatch.setattr(rto_service, "split_credit", boom)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    with TestClient(app, raise_server_exceptions=False) as client:
        r = signed_webhook(client, mock_payload(transaction_id="MM-X", reference=number))
    assert r.status_code == 500
    db.rollback()  # what closing the request's session does in production
    assert _count(db, PaymentEvent) == 0
    receipts = db.scalars(
        select(JournalEntry).where(JournalEntry.source_type == "mobile_money_receipt")
    ).all()
    assert receipts == []


def test_reversed_split_counts_rent_again(
    client: TestClient, db: Session, tenant, landlord, number
) -> None:
    agreement = make_agreement(db, tenant, landlord)
    r = simulate(client, number, 500_000, "MM-1")
    split_entry = ledger_service.get_entry_by_no(db, r["split_entry_no"])
    ledger_service.reverse_entry(
        db, entry_id=split_entry.id, reason="Wrong tenant", actor_type="operator", actor_id=None
    )
    f = rto_service.agreement_figures(db, agreement)
    assert (f.rent_applied, f.equity, f.unapplied_credit) == (0, 0, 500_000)
    [view] = rto_service.split_history(db, agreement)
    assert view.reversed is True

    r2 = simulate(client, number, 100_000, "MM-2")
    receipts, rent, _ = _codes(agreement)
    assert _lines(db, r2["split_entry_no"]) == {(receipts, "D", 100_000), (rent, "C", 100_000)}


# ---- concurrency (FR-008) ------------------------------------------------------------------


@pytest.fixture
def scratch_engine() -> Engine:
    """A throwaway, fully migrated database: this test needs real commits from two threads."""
    url = make_url(get_settings().test_database_url)
    name = f"rto_conc_{uuid.uuid4().hex[:10]}"
    admin_engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    scratch_url = url.set(database=name)
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["dburl"] = scratch_url.render_as_string(hide_password=False)
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    eng = create_engine(scratch_url)
    try:
        yield eng
    finally:
        eng.dispose()
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin_engine.dispose()


def test_concurrent_payments_split_serially(scratch_engine: Engine) -> None:
    """Two simultaneous 200,000 payments: exactly 200,000 to rent and 200,000 to equity."""
    with Session(scratch_engine, expire_on_commit=False) as db:
        tenant = make_tenant(db, TENANT_PHONE)
        landlord = make_landlord(db)
        agreement = make_agreement(db, tenant, landlord)
        number = issue_number(db, tenant)

    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def pay(txn: str) -> None:
        try:
            with Session(scratch_engine, expire_on_commit=False) as s:
                barrier.wait(timeout=10)
                payments_service.simulate(
                    s,
                    get_mock_provider(),
                    enabled=True,
                    control_number=number,
                    amount=200_000,
                    txn_id=txn,
                )
        except BaseException as exc:  # noqa: BLE001 - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=pay, args=(f"MM-C{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []

    with Session(scratch_engine) as db:
        fresh = rto_service.get_agreement(db, agreement.id)
        f = rto_service.agreement_figures(db, fresh)
        assert (f.rent_applied, f.equity, f.unapplied_credit) == (200_000, 200_000, 0)
        assert _count(db, RtoSplit) == 2
