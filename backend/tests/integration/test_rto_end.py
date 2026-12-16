"""US4: an admin converts or forfeits an agreement in default, settling its escrow.

Agreement: start 5 March 2026, rent 200,000, 5% fee, default after 3 late months. A payment
back-dated to before the start goes entirely to equity. On 20 May 2026 three months are due and
late: rent owed 600,000 and fees 3 x 10,000.
"""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.rto import InvalidTerms
from app.models import AuditLog, RtoLateFee
from app.services import ledger as ledger_service
from app.services import rto as rto_service
from tests.conftest import (
    dar,
    issue_number,
    make_agreement,
    make_landlord,
    make_tenant,
    pay_at,
    simulate,
    trial_balance_ok,
)

START = dar(2026, 3, 5).date()
IN_DEFAULT = dar(2026, 5, 20)


@pytest.fixture
def tenant(db: Session):
    return make_tenant(db, "0712345123")


@pytest.fixture
def landlord(db: Session):
    return make_landlord(db)


@pytest.fixture
def number(db: Session, tenant) -> str:
    return issue_number(db, tenant)


@pytest.fixture
def agreement(db: Session, tenant, landlord):
    return make_agreement(
        db, tenant, landlord, start=START, rent=200_000, price=20_000_000, late_fee_bps=500
    )


def _end(db: Session, agreement, outcome: str = "forfeited", when=IN_DEFAULT, **kw):
    return rto_service.end_agreement(
        db,
        agreement_id=agreement.id,
        outcome=outcome,
        reason=kw.get("reason", "Three months unpaid; tenant moved out"),
        actor_type="operator",
        actor_id=None,
        now=when,
    )


def _lines(entry) -> set[tuple[str, str, int]]:
    return {(p.account.code, p.side, p.amount) for p in entry.postings}


def test_forfeit_settles_arrears_and_fees_then_refunds(db: Session, agreement, number) -> None:
    pay_at(db, number, 2_000_000, "MM-1", dar(2026, 3, 1))  # before the start: all equity
    assert rto_service.agreement_figures(db, agreement, IN_DEFAULT).status == "in_default"

    ending = _end(db, agreement)

    assert (ending.escrow_balance, ending.rent_owed, ending.fees_owed) == (
        2_000_000,
        600_000,
        30_000,
    )
    assert (ending.to_landlord, ending.to_tenant, ending.shortfall) == (630_000, 1_370_000, 0)
    entry = ending.journal_entry
    assert entry.source_type == "rto_settlement" and entry.source_ref == f"end:{agreement.id}"
    assert _lines(entry) == {
        (agreement.escrow_account.code, "D", 2_000_000),
        (agreement.rent_payable_account.code, "C", 630_000),
        (f"2100-{agreement.tenant_user_id.hex[:12]}", "C", 1_370_000),
    }
    fresh = rto_service.get_agreement(db, agreement.id)
    assert fresh.is_active is False
    f = rto_service.agreement_figures(db, fresh)
    assert (f.status, f.equity) == ("forfeited", 0)
    # The settlement reached the landlord, but it is not split rent (research R6).
    assert (f.rent_applied, f.paid_to_landlord, f.overdue_amount) == (0, 630_000, 0)
    assert trial_balance_ok(db)


def test_paid_to_landlord_adds_split_rent_and_fees_to_the_settlement(
    db: Session, agreement, number
) -> None:
    pay_at(db, number, 1_000_000, "MM-1", dar(2026, 3, 1))  # all equity
    # Month 1 is late (deadline 12 March); this pays its 10,000 fee and 200,000 rent.
    pay_at(db, number, 210_000, "MM-2", dar(2026, 3, 20))
    before = rto_service.agreement_figures(db, agreement, dar(2026, 3, 21))
    assert (before.rent_applied, before.paid_to_landlord) == (200_000, 210_000)

    ending = _end(db, agreement, when=dar(2026, 6, 20))
    f = rto_service.agreement_figures(db, rto_service.get_agreement(db, agreement.id))
    assert f.rent_applied == 200_000
    assert f.paid_to_landlord == 210_000 + ending.to_landlord
    assert ending.to_landlord > 0


def test_fees_due_at_ending_are_charged_first(db: Session, agreement) -> None:
    _end(db, agreement)
    fees = db.scalars(select(RtoLateFee).where(RtoLateFee.agreement_id == agreement.id)).all()
    assert [(f.month_index, f.trigger) for f in fees] == [
        (1, "ending"),
        (2, "ending"),
        (3, "ending"),
    ]


def test_shortfall_when_escrow_is_too_small(db: Session, agreement, number) -> None:
    pay_at(db, number, 400_000, "MM-1", dar(2026, 3, 1))
    ending = _end(db, agreement, "converted")
    assert (ending.to_landlord, ending.to_tenant, ending.shortfall) == (400_000, 0, 230_000)
    assert _lines(ending.journal_entry) == {
        (agreement.escrow_account.code, "D", 400_000),
        (agreement.rent_payable_account.code, "C", 400_000),
    }
    assert rto_service.agreement_figures(db, agreement).status == "converted"


def test_zero_escrow_ends_without_an_entry(db: Session, agreement) -> None:
    ending = _end(db, agreement)
    assert ending.journal_entry_id is None
    assert (ending.escrow_balance, ending.to_landlord, ending.shortfall) == (0, 0, 630_000)


@pytest.mark.parametrize("when", [dar(2026, 3, 10), dar(2026, 3, 20), dar(2026, 4, 20)])
def test_only_in_default_can_be_ended(db: Session, agreement, when) -> None:
    """Current (10 March) and late (20 March, 20 April) agreements are refused."""
    with pytest.raises(rto_service.NotInDefaultError):
        _end(db, agreement, when=when)
    assert rto_service.get_agreement(db, agreement.id).is_active is True


def test_cannot_end_twice(db: Session, agreement) -> None:
    _end(db, agreement)
    with pytest.raises(rto_service.AgreementEndedError):
        _end(db, agreement)


def test_bad_outcome_or_reason_is_refused(db: Session, agreement) -> None:
    with pytest.raises(InvalidTerms):
        _end(db, agreement, "paused")
    with pytest.raises(InvalidTerms):
        _end(db, agreement, reason="  x ")


def test_after_ending_payments_are_not_split_and_a_new_agreement_is_allowed(
    client, db: Session, tenant, landlord, agreement, number
) -> None:
    _end(db, agreement)
    r = simulate(client, number, 100_000, "MM-AFTER")
    assert r["split_entry_no"] is None
    assert rto_service.active_agreement(db, tenant.id) is None
    again = make_agreement(db, tenant, landlord, label="Kigamboni plot 14")
    assert again.is_active is True


def test_ending_is_audited_without_phones(db: Session, agreement, number) -> None:
    pay_at(db, number, 2_000_000, "MM-1", dar(2026, 3, 1))
    _end(db, agreement)
    [audit] = db.scalars(select(AuditLog).where(AuditLog.action == "rto.agreement_ended")).all()
    d = audit.details
    assert (d["outcome"], d["to_landlord"], d["to_tenant"], d["shortfall"]) == (
        "forfeited",
        630_000,
        1_370_000,
        0,
    )
    assert d["entry_no"] == ledger_service.get_entry(db, _end_entry_id(db, agreement)).entry_no
    assert "712345123" not in str(d) and "754222333" not in str(d)


def _end_entry_id(db: Session, agreement):
    return rto_service.get_agreement(db, agreement.id).ending.journal_entry_id


def test_threshold_one_defaults_after_a_single_late_month(
    db: Session, tenant, landlord, number
) -> None:
    agreement = make_agreement(
        db, tenant, landlord, start=START, late_fee_bps=500, default_after_months=1
    )
    pay_at(db, number, 1_000_000, "MM-1", dar(2026, 3, 1))
    ending = _end(db, agreement, when=dar(2026, 3, 20))
    assert (ending.rent_owed, ending.fees_owed, ending.to_tenant) == (200_000, 10_000, 790_000)
