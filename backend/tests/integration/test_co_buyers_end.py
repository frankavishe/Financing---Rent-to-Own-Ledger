"""US4: an ending returns the escrow left to the co-buyers in proportion to their contributions.

Same agreement as the 005 ending tests: start 5 March 2026, rent 200,000, 5% fee, default after
3 late months. Payments back-dated to before the start go entirely to equity. On 20 May 2026
rent owed is 600,000 and fees 30,000, so a 2,000,000 escrow leaves 1,370,000 to return.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, RtoCoBuyer, RtoEndingReturn
from app.services import rto as rto_service
from tests.conftest import (
    dar,
    issue_number,
    make_agreement,
    make_co_buyer,
    make_landlord,
    make_tenant,
    pay_at,
    trial_balance_ok,
)

START = dar(2026, 3, 5).date()
IN_DEFAULT = dar(2026, 5, 20)
LEAD_PHONE, JUMA_PHONE, NEEMA_PHONE = "0712345123", "0713000444", "0713000555"
PHONE_DIGITS = ("712345123", "713000444", "713000555", "754222333")


@pytest.fixture
def lead(db: Session):
    return make_tenant(db, LEAD_PHONE, "Amina Juma")


@pytest.fixture
def landlord(db: Session):
    return make_landlord(db)


@pytest.fixture
def agreement(db: Session, lead, landlord):
    return make_agreement(
        db, lead, landlord, start=START, rent=200_000, price=20_000_000, late_fee_bps=500
    )


@pytest.fixture
def juma(db: Session, agreement):
    return make_co_buyer(db, agreement, JUMA_PHONE, "Juma Ali")


def _end(db: Session, agreement, outcome: str = "forfeited"):
    return rto_service.end_agreement(
        db,
        agreement_id=agreement.id,
        outcome=outcome,
        reason="Three months unpaid; co-buyers moved out",
        actor_type="operator",
        actor_id=None,
        now=IN_DEFAULT,
    )


def _receipts(person) -> str:
    return f"2100-{person.id.hex[:12]}"


def test_spec_example_settles_in_one_entry(db: Session, agreement, lead, juma) -> None:
    pay_at(db, issue_number(db, lead), 1_500_000, "MM-A", dar(2026, 3, 1))
    pay_at(db, issue_number(db, juma), 500_000, "MM-B", dar(2026, 3, 1))

    ending = _end(db, agreement)

    assert (ending.escrow_balance, ending.to_landlord, ending.to_tenant) == (
        2_000_000,
        630_000,
        1_370_000,
    )
    lines = {(p.account.code, p.side, p.amount) for p in ending.journal_entry.postings}
    assert lines == {
        (agreement.escrow_account.code, "D", 2_000_000),
        (agreement.rent_payable_account.code, "C", 630_000),
        (_receipts(lead), "C", 1_027_500),
        (_receipts(juma), "C", 342_500),
    }
    returns = {(r.user_id, r.amount) for r in ending.returns}
    assert returns == {(lead.id, 1_027_500), (juma.id, 342_500)}
    # SC-003: landlord + returns = escrow, and the rows add up to to_tenant.
    assert ending.to_landlord + sum(r.amount for r in ending.returns) == ending.escrow_balance
    assert rto_service.unapplied_credit_of(db, lead.id) == 1_027_500
    assert rto_service.unapplied_credit_of(db, juma.id) == 342_500
    assert trial_balance_ok(db)


def test_zero_contribution_gets_nothing(db: Session, agreement, lead, juma) -> None:
    pay_at(db, issue_number(db, lead), 2_000_000, "MM-A", dar(2026, 3, 1))
    ending = _end(db, agreement)
    assert [(r.user_id, r.amount) for r in ending.returns] == [(lead.id, 1_370_000)]
    assert rto_service.unapplied_credit_of(db, juma.id) == 0


def test_memberships_end_and_co_buyers_can_join_again(
    db: Session, agreement, lead, juma, landlord
) -> None:
    pay_at(db, issue_number(db, juma), 500_000, "MM-B", dar(2026, 3, 1))
    ending = _end(db, agreement)
    rows = db.scalars(select(RtoCoBuyer).where(RtoCoBuyer.agreement_id == agreement.id)).all()
    assert {(m.user_id, m.left_reason, m.left_at) for m in rows} == {
        (lead.id, "ended", ending.created_at),
        (juma.id, "ended", ending.created_at),
    }
    assert rto_service.active_agreement(db, juma.id) is None
    # Both may join a new agreement: Juma leads one, Amina joins it.
    second = make_agreement(db, juma, landlord, label="Second home")
    rto_service.add_co_buyer(
        db, agreement_id=second.id, user=lead, actor_type="operator", actor_id=None
    )
    assert rto_service.active_agreement(db, lead.id).id == second.id
    # /me/last now resolves to the newer, live membership.
    assert rto_service.last_agreement(db, juma).id == second.id


def test_removed_co_buyer_is_left_out(db: Session, agreement, lead, juma) -> None:
    neema = make_co_buyer(db, agreement, NEEMA_PHONE, "Neema Said")
    rto_service.remove_co_buyer(
        db,
        agreement_id=agreement.id,
        user_id=neema.id,
        reason="Added by mistake",
        actor_type="operator",
        actor_id=None,
    )
    pay_at(db, issue_number(db, lead), 1_000_000, "MM-A", dar(2026, 3, 1))
    pay_at(db, issue_number(db, juma), 1_000_000, "MM-B", dar(2026, 3, 1))
    ending = _end(db, agreement)
    assert {(r.user_id, r.amount) for r in ending.returns} == {
        (lead.id, 685_000),
        (juma.id, 685_000),
    }
    left = db.scalars(select(RtoCoBuyer).where(RtoCoBuyer.user_id == neema.id)).one()
    assert left.left_reason == "removed"


def test_ended_cap_table_is_frozen(db: Session, agreement, lead, juma) -> None:
    pay_at(db, issue_number(db, lead), 1_500_000, "MM-A", dar(2026, 3, 1))
    pay_at(db, issue_number(db, juma), 500_000, "MM-B", dar(2026, 3, 1))
    before = rto_service.cap_table(db, agreement)
    _end(db, agreement)
    fresh = rto_service.get_agreement(db, agreement.id)
    after = rto_service.cap_table(db, fresh)
    assert [r.contributed for r in after.rows] == [r.contributed for r in before.rows]
    assert [r.equity_share_pct for r in after.rows] == [r.equity_share_pct for r in before.rows]
    assert (after.total_contributed, after.unattributed) == (2_000_000, 0)
    assert rto_service.equity_of(db, fresh) == 0  # the escrow itself was settled


def test_ending_audit_lists_returns_without_phones(db: Session, agreement, lead, juma) -> None:
    pay_at(db, issue_number(db, lead), 1_500_000, "MM-A", dar(2026, 3, 1))
    pay_at(db, issue_number(db, juma), 500_000, "MM-B", dar(2026, 3, 1))
    _end(db, agreement)
    [audit] = db.scalars(select(AuditLog).where(AuditLog.action == "rto.agreement_ended")).all()
    assert audit.details["returns"] == [
        {"user_id": str(lead.id), "amount": 1_027_500},
        {"user_id": str(juma.id), "amount": 342_500},
    ]
    assert not any(d in str(audit.details) for d in PHONE_DIGITS)


def test_no_escrow_no_returns(db: Session, agreement, juma) -> None:
    ending = _end(db, agreement)
    assert ending.journal_entry_id is None and ending.returns == []
    assert db.scalars(select(RtoEndingReturn)).all() == []
