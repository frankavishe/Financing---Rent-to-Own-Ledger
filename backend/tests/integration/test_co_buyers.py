"""Phase 006: co-buyers on one agreement, attributed splits, the cap table and who sees what.

Default agreement: price 60,000,000, rent 200,000, starting today, so 200,000 rent is owed.
Amina (the tenant) is the lead; Juma is added as a co-buyer.
"""

import logging
import random
import threading
import uuid
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.adapters.payments import get_mock_provider
from app.cli import main as cli_main
from app.domain.ledger import AccountType, Line, Side
from app.models import AuditLog, RtoSplit
from app.services import ledger as ledger_service
from app.services import payments as payments_service
from app.services import rto as rto_service
from tests.conftest import (
    admin_headers,
    bearer,
    dar,
    issue_number,
    login_token,
    make_agreement,
    make_co_buyer,
    make_landlord,
    make_tenant,
    make_user,
    mock_payload,
    pay_at,
    scratch_database,
    signed_webhook,
    trial_balance_ok,
)

LEAD_PHONE, JUMA_PHONE, NEEMA_PHONE = "0712345123", "0713000444", "0713000555"
LANDLORD_PHONE, LANDLORD2_PHONE, OUTSIDER_PHONE = "0754222333", "0754222444", "0713000666"
PHONE_DIGITS = (
    "712345123",
    "713000444",
    "713000555",
    "754222333",
    "754222444",
    "713000666",
    "754000111",
)


@pytest.fixture
def admin(client: TestClient, db: Session) -> dict:
    return admin_headers(client, db)


@pytest.fixture
def lead(db: Session):
    return make_tenant(db, LEAD_PHONE, "Amina Juma")


@pytest.fixture
def landlord(db: Session):
    return make_landlord(db, LANDLORD_PHONE)


@pytest.fixture
def agreement(db: Session, lead, landlord):
    return make_agreement(db, lead, landlord)


@pytest.fixture
def juma(db: Session, agreement):
    return make_co_buyer(db, agreement, JUMA_PHONE, "Juma Ali")


def _headers(client: TestClient, phone: str) -> dict:
    return bearer(login_token(client, phone))


def _pay(db: Session, person, amount: int, txn: str) -> RtoSplit | None:
    """A payment credited to `person` through the real intake path; returns its split."""
    result = payments_service.simulate(
        db,
        get_mock_provider(),
        enabled=True,
        control_number=issue_number(db, person),
        amount=amount,
        txn_id=txn,
    )
    return db.scalars(
        select(RtoSplit).where(RtoSplit.payment_event_id == result.event.id)
    ).one_or_none()


def _view(db: Session, agreement, split: RtoSplit) -> tuple[int, int, int, int]:
    v = rto_service.split_views(db, agreement, [split])[0]
    return v.fee, v.rent, v.equity, v.unapplied


def _add(client: TestClient, admin: dict, agreement_id, phone: str):
    return client.post(
        f"/rto/agreements/{agreement_id}/co-buyers", json={"phone": phone}, headers=admin
    )


def _remove(client: TestClient, admin: dict, agreement_id, user_id, reason="Added by mistake"):
    return client.post(
        f"/rto/agreements/{agreement_id}/co-buyers/{user_id}/remove",
        json={"reason": reason},
        headers=admin,
    )


def _audits(db: Session, prefix: str = "rto.") -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action.startswith(prefix))))


def _no_phones(text: str) -> None:
    for digits in PHONE_DIGITS:
        assert digits not in text, digits


def _old_agreement(db: Session, lead, landlord):
    """An agreement started 5 March 2026 with nothing paid: in default by now."""
    return make_agreement(db, lead, landlord, start=dar(2026, 3, 5).date(), price=20_000_000)


def _end(db: Session, agreement) -> None:
    rto_service.end_agreement(
        db,
        agreement_id=agreement.id,
        outcome="forfeited",
        reason="Nothing paid since March",
        actor_type="operator",
        actor_id=None,
    )


# ---- US1: adding and removing co-buyers ----------------------------------------------------


def test_add_co_buyer(client: TestClient, db: Session, admin, agreement, lead) -> None:
    make_tenant(db, JUMA_PHONE, "Juma Ali")
    r = _add(client, admin, agreement.id, JUMA_PHONE)
    assert r.status_code == 201, r.text
    body = r.json()
    assert [(c["name"], c["is_lead"], c["left_reason"]) for c in body["co_buyers"]] == [
        ("Amina Juma", True, None),
        ("Juma Ali", False, None),
    ]
    assert body["co_buyer_count"] == 2
    assert [row["name"] for row in body["cap_table"]["rows"]] == ["Amina Juma", "Juma Ali"]
    _no_phones(r.text)
    [audit] = _audits(db, "rto.co_buyer_added")
    assert audit.details["co_buyer_count"] == 2 and audit.details["is_lead"] is False
    _no_phones(str(audit.details))


def test_add_refusals(client: TestClient, db: Session, admin, agreement, juma, landlord) -> None:
    neema = make_tenant(db, NEEMA_PHONE, "Neema Said")
    make_agreement(db, neema, landlord, label="Neema's own house")
    make_user(db, ["lender"], OUTSIDER_PHONE, "Lender Person")
    cases = [
        (NEEMA_PHONE, 409, "Already a co-buyer on an active agreement"),
        (JUMA_PHONE, 409, "Already a co-buyer on an active agreement"),
        (OUTSIDER_PHONE, 422, "Co-buyer must have the tenant role"),
        (LANDLORD_PHONE, 422, "The landlord cannot be a co-buyer"),
        ("0799999999", 404, "No user with that phone"),
    ]
    for phone, code, detail in cases:
        r = _add(client, admin, agreement.id, phone)
        assert (r.status_code, r.json()["detail"]) == (code, detail), phone
        _no_phones(r.text)
    assert _add(client, admin, agreement.id, "12").status_code == 422
    r = _add(client, admin, uuid.uuid4(), JUMA_PHONE)
    assert (r.status_code, r.json()["detail"]) == (404, "Agreement not found")


def test_at_most_ten_co_buyers(client: TestClient, db: Session, admin, agreement, juma) -> None:
    for i in range(8):  # lead + Juma + 8 = 10
        make_co_buyer(db, agreement, f"07140001{i:02d}", f"Member {i}")
    make_tenant(db, NEEMA_PHONE, "Neema Said")
    r = _add(client, admin, agreement.id, NEEMA_PHONE)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "An agreement can have at most 10 co-buyers",
    )
    assert rto_service.live_co_buyer_count(db, agreement.id) == 10


def test_cannot_add_to_an_ended_agreement(
    client: TestClient, db: Session, admin, lead, landlord
) -> None:
    old = _old_agreement(db, lead, landlord)
    _end(db, old)
    make_tenant(db, JUMA_PHONE, "Juma Ali")
    r = _add(client, admin, old.id, JUMA_PHONE)
    assert (r.status_code, r.json()["detail"]) == (409, "Agreement is not active")
    r = _remove(client, admin, old.id, lead.id)
    assert (r.status_code, r.json()["detail"]) == (409, "Agreement is not active")


def test_remove_and_add_again(client: TestClient, db: Session, admin, agreement, juma) -> None:
    r = _remove(client, admin, agreement.id, juma.id)
    assert r.status_code == 200, r.text
    assert r.json()["co_buyer_count"] == 1
    assert [c["left_reason"] for c in r.json()["co_buyers"]] == [None, "removed"]
    assert _pay(db, juma, 100_000, "MM-R") is None  # a removed co-buyer's payment stays unsplit

    r = _add(client, admin, agreement.id, JUMA_PHONE)  # a new row
    assert r.status_code == 201, r.text
    assert [(c["name"], c["left_reason"]) for c in r.json()["co_buyers"]] == [
        ("Amina Juma", None),
        ("Juma Ali", "removed"),
        ("Juma Ali", None),
    ]
    [removed] = _audits(db, "rto.co_buyer_removed")
    assert removed.details["reason"] == "Added by mistake"
    _no_phones(str(removed.details))


def test_remove_refusals(client: TestClient, db: Session, admin, agreement, lead, juma) -> None:
    r = _remove(client, admin, agreement.id, lead.id)
    assert (r.status_code, r.json()["detail"]) == (409, "The lead co-buyer cannot be removed")
    r = _remove(client, admin, agreement.id, juma.id, reason="x")
    assert (r.status_code, r.json()["detail"]) == (422, "Reason must be 3-500 characters")
    r = _remove(client, admin, agreement.id, uuid.uuid4())
    assert (r.status_code, r.json()["detail"]) == (404, "Not a co-buyer of this agreement")
    r = _remove(client, admin, uuid.uuid4(), juma.id)
    assert r.status_code == 404

    _pay(db, juma, 300_000, "MM-J")  # rent 200,000 then 100,000 equity
    r = _remove(client, admin, agreement.id, juma.id)
    assert (r.status_code, r.json()["detail"]) == (409, "Co-buyer has contributed equity")


def test_paying_only_rent_does_not_block_removal(
    client: TestClient, db: Session, admin, agreement, juma
) -> None:
    _pay(db, juma, 150_000, "MM-J")  # all rent: no equity contributed
    assert _remove(client, admin, agreement.id, juma.id).status_code == 200


def test_only_admins_manage_co_buyers(client: TestClient, db: Session, agreement, juma) -> None:
    for phone in (LANDLORD_PHONE, LEAD_PHONE):
        headers = _headers(client, phone)
        assert _add(client, headers, agreement.id, JUMA_PHONE).status_code == 403
        assert _remove(client, headers, agreement.id, juma.id).status_code == 403


# ---- US2: attributed splits ----------------------------------------------------------------


def test_payments_are_split_and_attributed(db: Session, agreement, lead, juma) -> None:
    b = _pay(db, juma, 500_000, "MM-B")
    assert (b.payer_user_id, _view(db, agreement, b)) == (juma.id, (0, 200_000, 300_000, 0))
    a = _pay(db, lead, 100_000, "MM-A")
    assert (a.payer_user_id, _view(db, agreement, a)) == (lead.id, (0, 0, 100_000, 0))
    payers = [x.details["payer_user_id"] for x in _audits(db, "rto.split_posted")]
    assert payers == [str(juma.id), str(lead.id)]


def test_suspense_allocation_is_attributed(
    client: TestClient, db: Session, admin, agreement, juma
) -> None:
    s = signed_webhook(client, mock_payload(transaction_id="MM-S", reference="x", amount=250_000))
    r = client.post(
        f"/payments/events/{s.json()['event_id']}/allocate",
        json={"tenant_phone": JUMA_PHONE, "note": "Payer called"},
        headers=admin,
    )
    assert r.status_code == 201, r.text
    [split] = db.scalars(select(RtoSplit)).all()
    assert (split.payer_user_id, _view(db, agreement, split)) == (
        juma.id,
        (0, 200_000, 50_000, 0),
    )


def test_replayed_notification_splits_once(db: Session, agreement, juma) -> None:
    first = _pay(db, juma, 500_000, "MM-B")
    again = _pay(db, juma, 500_000, "MM-B")
    assert first.id == again.id
    assert len(db.scalars(select(RtoSplit)).all()) == 1


def test_full_escrow_leaves_the_rest_with_the_payer(db: Session, lead, landlord) -> None:
    small = make_agreement(db, lead, landlord, price=500_000, rent=200_000)
    juma = make_co_buyer(db, small, JUMA_PHONE, "Juma Ali")
    split = _pay(db, juma, 900_000, "MM-B")
    assert _view(db, small, split) == (0, 200_000, 500_000, 200_000)
    assert rto_service.unapplied_credit_of(db, juma.id) == 200_000
    assert rto_service.unapplied_credit_of(db, lead.id) == 0


def test_apply_credit_per_co_buyer(client: TestClient, db: Session, admin, agreement, lead) -> None:
    neema = make_tenant(db, NEEMA_PHONE, "Neema Said")
    assert _pay(db, neema, 300_000, "MM-N") is None  # no agreement yet: unapplied credit
    rto_service.add_co_buyer(
        db, agreement_id=agreement.id, user=neema, actor_type="operator", actor_id=None
    )
    url = f"/rto/agreements/{agreement.id}/apply-credit"

    r = client.post(url, headers=admin)  # the lead's credit: none
    assert (r.status_code, r.json()["detail"]) == (409, "No unapplied credit")
    r = client.post(url, json={"user_id": str(uuid.uuid4())}, headers=admin)
    assert (r.status_code, r.json()["detail"]) == (404, "Not a co-buyer of this agreement")

    r = client.post(url, json={"user_id": str(neema.id)}, headers=admin)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["payer"] == {"user_id": str(neema.id), "name": "Neema Said"}
    assert (out["rent"]["amount"], out["equity"]["amount"]) == (200_000, 100_000)
    [audit] = _audits(db, "rto.credit_applied")
    assert audit.details["payer_user_id"] == str(neema.id)


def test_concurrent_payments_from_two_co_buyers() -> None:
    """Two co-buyers pay 200,000 at once: rent is covered exactly once (FR-007)."""
    with scratch_database() as (engine, _):
        with Session(engine, expire_on_commit=False) as db:
            lead = make_tenant(db, LEAD_PHONE, "Amina Juma")
            agreement = make_agreement(db, lead, make_landlord(db, LANDLORD_PHONE))
            juma = make_co_buyer(db, agreement, JUMA_PHONE, "Juma Ali")
            numbers = [issue_number(db, lead), issue_number(db, juma)]
        _race(engine, numbers)
        with Session(engine) as db:
            fresh = rto_service.get_agreement(db, agreement.id)
            views = rto_service.split_history(db, fresh)
            assert len(views) == 2
            assert sum(v.rent for v in views) == 200_000
            assert sum(v.fee + v.rent + v.equity + v.unapplied for v in views) == 400_000
            table = rto_service.cap_table(db, fresh)
            assert table.total_contributed == 200_000 and table.unattributed == 0
            assert trial_balance_ok(db)


def _race(engine: Engine, numbers: list[str]) -> None:
    barrier = threading.Barrier(len(numbers))
    errors: list[BaseException] = []

    def pay(number: str, txn: str) -> None:
        try:
            with Session(engine, expire_on_commit=False) as s:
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

    threads = [threading.Thread(target=pay, args=(n, f"MM-C{i}")) for i, n in enumerate(numbers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert errors == []


# ---- US3: the cap table --------------------------------------------------------------------


def _amounts(table) -> list[tuple[str, int, str, str]]:
    return [
        (r.member.user.full_name, r.contributed, f"{r.equity_share_pct}", f"{r.property_pct}")
        for r in table.rows
    ]


def test_spec_example_cap_table(
    client: TestClient, db: Session, admin, agreement, lead, juma
) -> None:
    _pay(db, lead, 500_000, "MM-A")  # rent 200,000 + equity 300,000
    _pay(db, juma, 100_000, "MM-B")
    table = rto_service.cap_table(db, agreement)
    assert _amounts(table) == [
        ("Amina Juma", 300_000, "75.00", "0.50"),
        ("Juma Ali", 100_000, "25.00", "0.16"),
    ]
    assert (table.total_contributed, f"{table.total_property_pct}") == (400_000, "0.66")
    assert (table.unattributed, table.shares_sum_below_100) == (0, False)

    out = client.get(f"/rto/agreements/{agreement.id}", headers=admin).json()["cap_table"]
    assert out["total_contributed"]["amount"] == 400_000
    assert (out["total_property_pct"], out["unattributed"], out["shares_sum_below_100"]) == (
        "0.66",
        None,
        False,
    )
    assert [(r["equity_share_pct"], r["property_pct"]) for r in out["rows"]] == [
        ("75.00", "0.50"),
        ("25.00", "0.16"),
    ]


def test_rounding_note_flag(db: Session, agreement, lead, juma) -> None:
    neema = make_co_buyer(db, agreement, NEEMA_PHONE, "Neema Said")
    _pay(db, lead, 300_000, "MM-A")  # 200,000 rent + 100,000 equity
    _pay(db, juma, 100_000, "MM-B")
    _pay(db, neema, 100_000, "MM-N")
    table = rto_service.cap_table(db, agreement)
    assert [f"{r.equity_share_pct}" for r in table.rows] == ["33.33", "33.33", "33.33"]
    assert table.shares_sum_below_100 is True


def test_all_zero_cap_table(db: Session, agreement, juma) -> None:
    table = rto_service.cap_table(db, agreement)
    assert _amounts(table) == [("Amina Juma", 0, "0.00", "0.00"), ("Juma Ali", 0, "0.00", "0.00")]
    assert (table.total_contributed, table.unattributed, table.shares_sum_below_100) == (
        0,
        0,
        False,
    )


def test_reversal_lowers_the_payers_contribution(db: Session, agreement, lead, juma) -> None:
    _pay(db, lead, 500_000, "MM-A")
    split = _pay(db, juma, 100_000, "MM-B")
    ledger_service.reverse_entry(
        db,
        entry_id=split.journal_entry_id,
        reason="Wrong payer",
        actor_type="operator",
        actor_id=None,
    )
    table = rto_service.cap_table(db, agreement)
    assert [r.contributed for r in table.rows] == [300_000, 0]
    assert table.total_contributed == rto_service.equity_of(db, agreement) == 300_000


def test_manual_escrow_entry_is_unattributed(db: Session, agreement, lead, juma) -> None:
    _pay(db, lead, 500_000, "MM-A")
    cash = ledger_service.create_account(
        db,
        code="1900-ADJ",
        name="Adjustments",
        type_=AccountType.ASSET,
        owner_user_id=None,
        actor_type="operator",
        actor_id=None,
    )
    ledger_service.post_entry(
        db,
        lines=[
            Line(cash.id, Side.DEBIT, 50_000),
            Line(agreement.escrow_account_id, Side.CREDIT, 50_000),
        ],
        description="Manual escrow top-up",
        source_ref="ADJ-ESCROW-1",
        actor_type="operator",
        actor_id=None,
    )
    table = rto_service.cap_table(db, agreement)
    assert [r.contributed for r in table.rows] == [300_000, 0]
    assert (table.unattributed, table.total_contributed) == (50_000, 350_000)
    assert table.rows[0].equity_share_pct == Decimal("100.00")


@pytest.mark.parametrize("seed", [6001, 6002])
def test_randomized_invariants(db: Session, lead, landlord, seed: int) -> None:
    """SC-001 and SC-002 over 200 random payments, applies and suspense allocations."""
    rng = random.Random(seed)  # noqa: S311 - deterministic test data
    agreement = make_agreement(
        db, lead, landlord, price=6_000_000, rent=200_000, start=dar(2026, 7, 1).date()
    )
    members = [lead] + [
        make_co_buyer(db, agreement, f"07150002{i:02d}", f"Member {i}")
        for i in range(rng.randint(1, 9))
    ]
    numbers = {m.id: issue_number(db, m) for m in members}
    credited = dict.fromkeys(numbers, 0)
    for step in range(200):
        who = rng.choice(members)
        roll = rng.random()
        amount = rng.randint(1, 400_000)
        if roll < 0.7:
            payments_service.simulate(
                db,
                get_mock_provider(),
                enabled=True,
                control_number=numbers[who.id],
                amount=amount,
                txn_id=f"R{seed}-{step}",
            )
            credited[who.id] += amount
        elif roll < 0.85:
            event = payments_service.simulate(
                db,
                get_mock_provider(),
                enabled=True,
                control_number="x",
                amount=amount,
                txn_id=f"S{seed}-{step}",
            ).event
            payments_service.allocate_suspense(
                db,
                event_id=event.id,
                tenant=who,
                note="random",
                actor_type="operator",
                actor_id=None,
            )
            credited[who.id] += amount
        else:
            try:
                rto_service.apply_unapplied(
                    db,
                    agreement_id=agreement.id,
                    user_id=who.id,
                    actor_type="operator",
                    actor_id=None,
                )
            except (rto_service.NoUnappliedCreditError, rto_service.NothingToApplyError):
                db.rollback()

    table = rto_service.cap_table(db, agreement)
    assert table.unattributed == 0
    assert sum(r.contributed for r in table.rows) == rto_service.equity_of(db, agreement)  # SC-001
    views = rto_service.split_history(db, agreement, limit=10_000)
    for m in members:  # SC-002: everything credited is either split or still unapplied
        split = sum(v.fee + v.rent + v.equity for v in views if v.split.payer_user_id == m.id)
        assert split + rto_service.unapplied_credit_of(db, m.id) == credited[m.id], m.full_name
    assert trial_balance_ok(db)


# ---- US3: who sees what --------------------------------------------------------------------


def test_co_buyer_view(client: TestClient, db: Session, agreement, lead, landlord) -> None:
    juma = make_tenant(db, JUMA_PHONE, "Juma Ali")
    _pay(db, juma, 70_000, "MM-EARLY")  # before joining: stays as Juma's unapplied credit
    rto_service.add_co_buyer(
        db, agreement_id=agreement.id, user=juma, actor_type="operator", actor_id=None
    )
    _pay(db, lead, 500_000, "MM-A")
    _pay(db, juma, 100_000, "MM-B")

    mine = client.get("/rto/agreements/me", headers=_headers(client, JUMA_PHONE))
    assert mine.status_code == 200, mine.text
    body = mine.json()
    assert body["id"] == str(agreement.id)
    assert [s["payer"]["name"] for s in body["splits"]] == ["Juma Ali"]
    assert body["unapplied_credit"]["amount"] == 70_000
    assert [r["name"] for r in body["cap_table"]["rows"]] == ["Amina Juma", "Juma Ali"]
    assert all(c["unapplied_credit"] is None for c in body["co_buyers"])
    _no_phones(mine.text)

    lead_view = client.get(f"/rto/agreements/{agreement.id}", headers=_headers(client, LEAD_PHONE))
    assert [s["payer"]["name"] for s in lead_view.json()["splits"]] == ["Amina Juma"]
    assert lead_view.json()["unapplied_credit"]["amount"] == 0

    make_tenant(db, NEEMA_PHONE, "Neema Said")
    other = client.get(f"/rto/agreements/{agreement.id}", headers=_headers(client, NEEMA_PHONE))
    assert other.status_code == 404


def test_admin_sees_every_payer_and_each_credit(
    client: TestClient, db: Session, admin, agreement, lead
) -> None:
    juma = make_tenant(db, JUMA_PHONE, "Juma Ali")
    _pay(db, juma, 70_000, "MM-EARLY")
    rto_service.add_co_buyer(
        db, agreement_id=agreement.id, user=juma, actor_type="operator", actor_id=None
    )
    _pay(db, lead, 500_000, "MM-A")
    _pay(db, juma, 100_000, "MM-B")
    body = client.get(f"/rto/agreements/{agreement.id}", headers=admin).json()
    assert sorted(s["payer"]["name"] for s in body["splits"]) == ["Amina Juma", "Juma Ali"]
    assert [(c["name"], c["unapplied_credit"]["amount"]) for c in body["co_buyers"]] == [
        ("Amina Juma", 0),
        ("Juma Ali", 70_000),
    ]
    assert body["unapplied_credit"]["amount"] == 0  # the lead's, as in 004


def test_single_tenant_agreement_shows_one_full_row(
    client: TestClient, db: Session, agreement, lead
) -> None:
    _pay(db, lead, 500_000, "MM-A")
    body = client.get("/rto/agreements/me", headers=_headers(client, LEAD_PHONE)).json()
    assert body["co_buyer_count"] == 1
    [row] = body["cap_table"]["rows"]
    assert (row["contributed"]["amount"], row["equity_share_pct"], row["property_pct"]) == (
        300_000,
        "100.00",
        body["ownership_pct"],
    )
    assert body["cap_table"]["total_property_pct"] == body["ownership_pct"]


def test_cap_table_updates_immediately(client: TestClient, db: Session, agreement, juma) -> None:
    headers = _headers(client, JUMA_PHONE)
    before = client.get("/rto/agreements/me", headers=headers).json()["cap_table"]
    _pay(db, juma, 300_000, "MM-B")
    after = client.get("/rto/agreements/me", headers=headers).json()["cap_table"]
    assert before["total_contributed"]["amount"] == 0
    assert after["total_contributed"]["amount"] == 100_000
    assert after["rows"][1]["equity_share_pct"] == "100.00"


def test_ending_reason_and_returns_for_every_co_buyer(
    client: TestClient, db: Session, admin, lead, landlord
) -> None:
    old = _old_agreement(db, lead, landlord)
    juma = make_co_buyer(db, old, JUMA_PHONE, "Juma Ali")
    # Escrow 4,000,000; 10 months' rent (2,000,000) is owed by now, so 2,000,000 is returned.
    pay_at(db, issue_number(db, lead), 3_000_000, "MM-A", dar(2026, 3, 1))
    pay_at(db, issue_number(db, juma), 1_000_000, "MM-B", dar(2026, 3, 1))
    _end(db, old)

    mine = client.get("/rto/agreements/me/last", headers=_headers(client, JUMA_PHONE)).json()
    assert mine["ending"]["reason"] == "Nothing paid since March"
    assert [(r["name"], r["user_id"]) for r in mine["ending"]["returns"]] == [
        ("Juma Ali", str(juma.id))
    ]
    assert mine["co_buyer_count"] == 2
    full = client.get(f"/rto/agreements/{old.id}", headers=admin).json()["ending"]["returns"]
    assert [r["name"] for r in full] == ["Amina Juma", "Juma Ali"]
    assert [r["amount"]["amount"] for r in full] == [1_500_000, 500_000]
    assert sum(r["amount"]["amount"] for r in full) == mine["ending"]["to_tenant"]["amount"]


# ---- US5: landlords ------------------------------------------------------------------------


def test_landlord_sees_co_buyers_and_cap_table(
    client: TestClient, db: Session, agreement, lead, juma
) -> None:
    _pay(db, lead, 500_000, "MM-A")
    _pay(db, juma, 100_000, "MM-B")
    r = client.get("/rto/landlord/agreements", headers=_headers(client, LANDLORD_PHONE))
    assert r.status_code == 200
    [item] = r.json()["items"]
    assert [c["name"] for c in item["co_buyers"]] == ["Amina Juma", "Juma Ali"]
    assert all(c["unapplied_credit"] is None for c in item["co_buyers"])
    assert [row["equity_share_pct"] for row in item["cap_table"]["rows"]] == ["75.00", "25.00"]
    assert "splits" not in item
    _no_phones(r.text)

    detail = client.get(f"/rto/agreements/{agreement.id}", headers=_headers(client, LANDLORD_PHONE))
    assert detail.json()["splits"] == []  # landlords never see co-buyers' receipts

    make_landlord(db, LANDLORD2_PHONE)
    r = client.get("/rto/landlord/agreements", headers=_headers(client, LANDLORD2_PHONE))
    assert r.json()["items"] == []


# ---- privacy (SC-007) ----------------------------------------------------------------------


def test_no_phone_numbers_anywhere(
    client: TestClient, db: Session, admin, lead, landlord, caplog, capsys
) -> None:
    caplog.set_level(logging.DEBUG)
    old = _old_agreement(db, lead, landlord)
    texts = [_add(client, admin, old.id, JUMA_PHONE).text]  # 404 first: Juma is not a user yet
    juma = make_tenant(db, JUMA_PHONE, "Juma Ali")
    neema = make_tenant(db, NEEMA_PHONE, "Neema Said")
    texts.append(_add(client, admin, old.id, JUMA_PHONE).text)
    assert (
        cli_main(
            ["add-co-buyer", "--agreement", str(old.id), "--phone", NEEMA_PHONE],
            session_factory=lambda: db,
        )
        == 0
    )
    texts.append(_remove(client, admin, old.id, neema.id).text)
    pay_at(db, issue_number(db, lead), 1_500_000, "MM-A", dar(2026, 3, 1))
    pay_at(db, issue_number(db, juma), 500_000, "MM-B", dar(2026, 3, 1))
    texts.append(
        client.post(
            f"/rto/agreements/{old.id}/end",
            json={"outcome": "forfeited", "reason": "Nothing paid since March"},
            headers=admin,
        ).text
    )
    for phone in (LEAD_PHONE, JUMA_PHONE):
        texts.append(client.get("/rto/agreements/me/last", headers=_headers(client, phone)).text)
    texts.append(
        client.get("/rto/landlord/agreements", headers=_headers(client, LANDLORD_PHONE)).text
    )
    captured = capsys.readouterr()
    texts += [captured.out, captured.err, caplog.text]
    texts += [str(a.details) for a in _audits(db)]
    for text in texts:
        _no_phones(text)
    assert {a.action for a in _audits(db)} >= {
        "rto.co_buyer_added",
        "rto.co_buyer_removed",
        "rto.split_posted",
        "rto.agreement_ended",
    }
