"""US2 + US3: late fees are charged once per late month, and payments cover them first.

Dates are fixed in 2026 (in the past), and payments are back-dated through the simulator's
`received_at`, so every scenario is deterministic.
"""

import random
import threading
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from app.adapters.payments import get_mock_provider
from app.domain.rto import DAR
from app.models import AuditLog, RtoLateFee, RtoSplit
from app.services import ledger as ledger_service
from app.services import payments as payments_service
from app.services import rto as rto_service
from tests.conftest import (
    admin_headers,
    dar,
    issue_number,
    make_agreement,
    make_landlord,
    make_tenant,
    mock_payload,
    pay_at,
    signed_webhook,
    trial_balance_ok,
)
from tests.integration.test_rto_split import scratch_engine  # noqa: F401 - fixture

TENANT_PHONE = "0712345123"
START = dar(2026, 3, 5).date()  # month k is due on the 5th; grace deadline the 12th
RENT = 200_000


@pytest.fixture
def tenant(db: Session):
    return make_tenant(db, TENANT_PHONE)


@pytest.fixture
def landlord(db: Session):
    return make_landlord(db)


@pytest.fixture
def number(db: Session, tenant) -> str:
    return issue_number(db, tenant)


@pytest.fixture
def agreement(db: Session, tenant, landlord):
    return make_agreement(
        db, tenant, landlord, start=START, rent=RENT, price=20_000_000, late_fee_bps=500
    )


def _fees(db: Session, agreement) -> list[RtoLateFee]:
    return rto_service.late_fee_history(db, agreement)


def _assess(db: Session, agreement, when, trigger: str = "check") -> list[RtoLateFee]:
    locked = rto_service._agreement_for_update(db, agreement.id)
    fees = rto_service.assess_agreement(
        db, locked, when, trigger=trigger, actor_type="system", actor_id=None
    )
    db.commit()
    return fees


def _split_of(db: Session, event_id) -> rto_service.SplitView:
    split = db.scalars(select(RtoSplit).where(RtoSplit.payment_event_id == event_id)).one()
    return rto_service.split_views(db, split.agreement, [split])[0]


def _count(db: Session, model) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


# ---- US2: charging -------------------------------------------------------------------------


def test_nothing_paid_month_becomes_late_after_the_deadline_day(db: Session, agreement) -> None:
    assert _assess(db, agreement, dar(2026, 3, 12, 23, 59)) == []  # last moment of grace
    [fee] = _assess(db, agreement, dar(2026, 3, 13, 0, 1))
    assert (fee.month_index, fee.due_date, fee.grace_deadline) == (
        1,
        dar(2026, 3, 5).date(),
        dar(2026, 3, 12).date(),
    )
    assert (fee.unpaid_at_deadline, fee.bps, fee.amount, fee.trigger) == (
        RENT,
        500,
        10_000,
        "check",
    )
    f = rto_service.agreement_figures(db, agreement, dar(2026, 3, 13, 9))
    assert (f.status, f.late_months, f.days_late, f.fees_owed) == ("late", 1, 1, 10_000)


def test_fee_basis_is_fixed_at_the_cutoff(db: Session, agreement, number) -> None:
    """Scenario 2: 50,000 before the deadline, 150,000 after it -> a fee of 7,500."""
    pay_at(db, number, 50_000, "MM-1", dar(2026, 3, 10))
    r = pay_at(db, number, 150_000, "MM-2", dar(2026, 3, 20))  # charges the fee lazily
    [fee] = _fees(db, agreement)
    assert (fee.unpaid_at_deadline, fee.amount, fee.trigger) == (150_000, 7_500, "payment")
    view = _split_of(db, r["event_id"])
    assert (view.fee, view.rent, view.equity) == (7_500, 142_500, 0)
    assert _assess(db, agreement, dar(2026, 3, 25)) == []  # nothing new to charge


def test_late_check_after_later_payments_uses_the_same_basis(
    db: Session, agreement, number
) -> None:
    """The amount does not depend on when the check runs (SC-001)."""
    # A: checked on time, then paid.
    pay_at(db, number, 50_000, "MM-A1", dar(2026, 3, 10))
    _assess(db, agreement, dar(2026, 3, 13))
    pay_at(db, number, 150_000, "MM-A2", dar(2026, 3, 20))
    # B: the same payments, never checked until months later.
    neema = make_tenant(db, "0713000444", "Neema")
    other = make_agreement(
        db, neema, make_landlord(db, "0754222444"), start=START, rent=RENT, late_fee_bps=500
    )
    other_number = issue_number(db, neema)
    pay_at(db, other_number, 50_000, "MM-B1", dar(2026, 3, 10))
    pay_at(db, other_number, 150_000, "MM-B2", dar(2026, 3, 20))
    _assess(db, other, dar(2026, 4, 1))
    first = {a.id: _fees(db, a)[0] for a in (agreement, other)}
    assert first[agreement.id].amount == first[other.id].amount == 7_500
    assert first[agreement.id].trigger == "check" and first[other.id].trigger == "payment"


def test_check_is_idempotent(db: Session, agreement) -> None:
    for _ in range(10):
        _assess(db, agreement, dar(2026, 5, 20))
    assert [f.month_index for f in _fees(db, agreement)] == [1, 2, 3]


def test_zero_rate_charges_nothing_but_the_month_is_late(db: Session, tenant, landlord) -> None:
    agreement = make_agreement(db, tenant, landlord, start=START, late_fee_bps=0)
    assert _assess(db, agreement, dar(2026, 3, 20)) == []
    f = rto_service.agreement_figures(db, agreement, dar(2026, 3, 20))
    assert (f.status, f.late_months, f.fees_owed) == ("late", 1, 0)


def test_fee_charge_is_audited_without_phones(db: Session, agreement) -> None:
    _assess(db, agreement, dar(2026, 3, 20))
    [audit] = db.scalars(select(AuditLog).where(AuditLog.action == "rto.late_fee_charged")).all()
    assert audit.entity_id == str(agreement.id)
    assert audit.details["amount"] == 10_000 and audit.details["trigger"] == "check"
    assert audit.details["late_fee_pct"] == "5.00"
    assert "712345123" not in str(audit.details) and "754222333" not in str(audit.details)


def test_fees_from_skips_months_before_go_live(db: Session, agreement) -> None:
    """Agreements that predate phase 005 are never charged for earlier months (R7)."""
    view = SimpleNamespace(
        is_active=True,
        late_fee_bps=500,
        start_date=START,
        grace_days=7,
        monthly_rent=RENT,
        fees_from=dar(2026, 4, 13).date(),  # after month 1's and month 2's deadlines
    )
    due = rto_service._due_fees(view, dar(2026, 5, 20), [], [])
    assert [d.month_index for d in due] == [3]


def test_reversed_split_does_not_rewrite_fee_history(db: Session, agreement, number) -> None:
    r = pay_at(db, number, RENT, "MM-1", dar(2026, 3, 10))  # month 1 paid on time
    split = db.scalars(select(RtoSplit).where(RtoSplit.payment_event_id == r["event_id"])).one()
    ledger_service.reverse_entry(
        db,
        entry_id=split.journal_entry_id,
        reason="Wrong tenant",
        actor_type="operator",
        actor_id=None,
    )
    # The reversal happens "now", long after month 1's cutoff: month 1 was paid at the time.
    fees = _assess(db, agreement, dar(2026, 4, 20))
    assert [(f.month_index, f.amount) for f in fees] == [(2, 10_000)]
    assert rto_service.rent_applied(db, agreement) == 0


def test_views_never_write_fee_rows(client: TestClient, db: Session, agreement, tenant) -> None:
    headers = admin_headers(client, db)
    r = client.get(f"/rto/agreements/{agreement.id}", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["fees_owed"]["amount"] > 0  # pending fees are shown...
    assert _count(db, RtoLateFee) == 0  # ...but not written


# ---- US3: fee-first split ------------------------------------------------------------------


def test_payment_covers_fee_then_rent_then_equity(db: Session, agreement, number) -> None:
    r = pay_at(db, number, 300_000, "MM-1", dar(2026, 3, 20))
    view = _split_of(db, r["event_id"])
    assert (view.fee, view.rent, view.equity, view.unapplied) == (10_000, 200_000, 90_000, 0)
    entry = db.get(RtoSplit, view.split.id).journal_entry
    lines = {(p.account.code, p.side, p.amount) for p in entry.postings}
    assert lines == {
        (f"2100-{agreement.tenant_user_id.hex[:12]}", "D", 300_000),
        (agreement.rent_payable_account.code, "C", 210_000),
        (agreement.escrow_account.code, "C", 90_000),
    }
    f = rto_service.agreement_figures(db, agreement, dar(2026, 3, 21))
    assert (f.status, f.fees_owed, f.rent_applied, f.rent_owed_now) == ("current", 0, RENT, 0)
    assert trial_balance_ok(db)


def test_small_payment_pays_part_of_the_fee(db: Session, agreement, number) -> None:
    r = pay_at(db, number, 6_000, "MM-1", dar(2026, 3, 20))
    view = _split_of(db, r["event_id"])
    assert (view.fee, view.rent, view.equity) == (6_000, 0, 0)
    f = rto_service.agreement_figures(db, agreement, dar(2026, 3, 20, 13))
    assert (f.fees_owed, f.rent_owed_now) == (4_000, RENT)


def test_apply_credit_covers_fees_first(db: Session, tenant, landlord, number) -> None:
    pay_at(db, number, 300_000, "MM-1", dar(2026, 2, 1))  # before any agreement: unapplied
    agreement = make_agreement(
        db, tenant, landlord, start=START, rent=RENT, price=20_000_000, late_fee_bps=500
    )
    record = rto_service.apply_unapplied(
        db, agreement_id=agreement.id, actor_type="operator", actor_id=None
    )
    view = rto_service.split_views(db, agreement, [record])[0]
    fees = _fees(db, agreement)
    assert fees and {f.trigger for f in fees} == {"apply"}
    total = sum(f.amount for f in fees)
    assert view.fee == min(300_000, total)
    assert view.fee + view.rent + view.equity + view.unapplied == 300_000


def test_webhook_replays_split_once_and_charge_once(
    client: TestClient, db: Session, agreement, number
) -> None:
    for _ in range(10):
        r = signed_webhook(
            client, mock_payload(transaction_id="MM-R", reference=number, amount=500_000)
        )
        assert r.status_code == 200, r.text
    assert _count(db, RtoSplit) == 1
    months = [f.month_index for f in _fees(db, agreement)]
    assert months == sorted(set(months))  # each month at most once


def test_randomized_sequence_reconciles(db: Session, tenant, landlord, number) -> None:
    """SC-002: fees paid + rent + equity + unapplied credit = everything credited."""
    rng = random.Random(42)  # noqa: S311 - deterministic test data
    agreement = make_agreement(
        db, tenant, landlord, start=START, rent=RENT, price=3_000_000, late_fee_bps=750
    )
    paid = 0
    day = 0
    for i in range(25):
        day += rng.randint(1, 12)
        when = dar(2026, 3, 1) + timedelta(days=day)
        if rng.random() < 0.3:
            _assess(db, agreement, when)
        amount = rng.randint(1_000, 400_000)
        pay_at(db, number, amount, f"MM-{i}", when)
        paid += amount
    f = rto_service.agreement_figures(db, agreement, dar(2026, 11, 30))
    timeline = rto_service._rent_timeline(db, agreement)
    fees_paid = rto_service._fees_paid(timeline)
    assert fees_paid + f.rent_applied + f.equity + f.unapplied_credit == paid
    assert fees_paid <= sum(x.amount for x in _fees(db, agreement))
    assert f.equity <= agreement.purchase_price
    assert trial_balance_ok(db)


# ---- concurrency ---------------------------------------------------------------------------


def test_check_and_payment_race_charge_once(scratch_engine: Engine) -> None:  # noqa: F811
    with Session(scratch_engine, expire_on_commit=False) as db:
        tenant = make_tenant(db, TENANT_PHONE)
        agreement = make_agreement(
            db, tenant, make_landlord(db), start=START, rent=RENT, late_fee_bps=500
        )
        number = issue_number(db, tenant)

    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def check() -> None:
        try:
            with Session(scratch_engine, expire_on_commit=False) as s:
                barrier.wait(timeout=10)
                rto_service.assess_all(s, trigger="check", actor_type="system", actor_id=None)
        except BaseException as exc:  # noqa: BLE001 - surfaced below
            errors.append(exc)

    def pay() -> None:
        try:
            with Session(scratch_engine, expire_on_commit=False) as s:
                barrier.wait(timeout=10)
                payments_service.simulate(
                    s,
                    get_mock_provider(),
                    enabled=True,
                    control_number=number,
                    amount=300_000,
                    txn_id="MM-RACE",
                )
        except BaseException as exc:  # noqa: BLE001 - surfaced below
            errors.append(exc)

    threads = [threading.Thread(target=check), threading.Thread(target=pay)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []

    with Session(scratch_engine) as db:
        fresh = rto_service.get_agreement(db, agreement.id)
        fees = rto_service.late_fee_history(db, fresh)
        months = [f.month_index for f in fees]
        assert months == sorted(set(months)) and months  # each late month exactly once
        assert rto_service.due_fees(db, fresh, datetime.now(DAR)) == []
        timeline = rto_service._rent_timeline(db, fresh)
        paid = rto_service._fees_paid(timeline)
        assert 0 < paid <= sum(f.amount for f in fees)
        assert trial_balance_ok(db)
