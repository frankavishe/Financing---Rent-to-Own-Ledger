"""Pure missed-payment rules (phase 005): deadlines, lateness, status, fees, fee-first split."""

import random
from datetime import UTC, date, datetime

import pytest

from app.domain.rto import (
    InvalidTerms,
    SplitParts,
    days_late,
    deadline_cutoff,
    fee_candidates,
    format_fee_pct,
    grace_deadline,
    late_fee,
    late_month_indices,
    month_due_date,
    month_unpaid,
    next_due,
    overdue_rent,
    parse_fee_pct,
    split,
    status,
    validate_late_terms,
    validate_reason,
)

RENT = 200_000


# ---- deadlines -----------------------------------------------------------------------------


def test_month_due_date_follows_the_start_day_clamped():
    start = date(2027, 1, 31)
    assert month_due_date(start, 1) == date(2027, 1, 31)
    assert month_due_date(start, 2) == date(2027, 2, 28)
    assert month_due_date(start, 3) == date(2027, 3, 31)
    assert month_due_date(start, 4) == date(2027, 4, 30)
    assert month_due_date(date(2027, 12, 5), 2) == date(2028, 1, 5)
    assert month_due_date(date(2028, 1, 31), 2) == date(2028, 2, 29)
    with pytest.raises(ValueError):
        month_due_date(start, 0)


@pytest.mark.parametrize(
    ("due", "grace", "deadline"),
    [
        (date(2027, 3, 5), 0, date(2027, 3, 5)),
        (date(2027, 3, 5), 7, date(2027, 3, 12)),
        (date(2027, 3, 5), 28, date(2027, 4, 2)),
        (date(2027, 2, 28), 7, date(2027, 3, 7)),
        (date(2027, 12, 28), 7, date(2028, 1, 4)),
    ],
)
def test_grace_deadline(due, grace, deadline):
    assert grace_deadline(due, grace) == deadline


def test_cutoff_is_midnight_dar_after_the_deadline():
    assert deadline_cutoff(date(2027, 3, 12)) == datetime(2027, 3, 12, 21, 0, tzinfo=UTC)
    assert deadline_cutoff(date(2027, 12, 31)) == datetime(2027, 12, 31, 21, 0, tzinfo=UTC)


# ---- lateness ------------------------------------------------------------------------------


def test_month_unpaid_covers_oldest_first():
    assert month_unpaid(1, RENT, 0) == RENT
    assert month_unpaid(1, RENT, 50_000) == 150_000
    assert month_unpaid(1, RENT, 250_000) == 0
    assert month_unpaid(2, RENT, 250_000) == 150_000
    assert month_unpaid(3, RENT, 250_000) == RENT


def test_not_late_on_the_deadline_day_late_the_next_day():
    start = date(2027, 3, 5)
    assert late_month_indices(start, RENT, 7, 0, date(2027, 3, 12)) == []
    assert late_month_indices(start, RENT, 7, 0, date(2027, 3, 13)) == [1]


def test_grace_zero_is_late_the_day_after_the_due_date():
    start = date(2027, 3, 5)
    assert late_month_indices(start, RENT, 0, 0, date(2027, 3, 5)) == []
    assert late_month_indices(start, RENT, 0, 0, date(2027, 3, 6)) == [1]


def test_grace_28_crosses_into_the_next_month():
    start = date(2027, 3, 5)
    assert late_month_indices(start, RENT, 28, 0, date(2027, 4, 2)) == []
    # On 3 April month 1 is late; month 2 (due 5 April) is not due yet.
    assert late_month_indices(start, RENT, 28, 0, date(2027, 4, 3)) == [1]


def test_partly_paid_month_is_still_late_and_paid_months_are_not():
    start = date(2027, 1, 5)
    today = date(2027, 3, 20)  # months 1-3 due and past grace
    assert late_month_indices(start, RENT, 7, 0, today) == [1, 2, 3]
    assert late_month_indices(start, RENT, 7, 250_000, today) == [2, 3]
    assert late_month_indices(start, RENT, 7, 600_000, today) == []


def test_days_late_from_the_oldest_late_month():
    start = date(2027, 1, 5)
    today = date(2027, 3, 20)
    late = late_month_indices(start, RENT, 7, 0, today)
    assert days_late(start, 7, late, today) == (today - date(2027, 1, 12)).days
    assert days_late(start, 7, [], today) == 0


def test_status_ladder():
    assert status(0, 3) == "current"
    assert status(1, 3) == "late"
    assert status(2, 3) == "late"
    assert status(3, 3) == "in_default"
    assert status(1, 1) == "in_default"
    assert status(5, 3, "forfeited") == "forfeited"


def test_next_due_is_the_oldest_uncovered_month():
    start = date(2027, 1, 5)
    today = date(2027, 1, 5)
    assert next_due(start, RENT, 7, 0, today) == (date(2027, 1, 5), date(2027, 1, 12))
    assert next_due(start, RENT, 7, 250_000, today) == (date(2027, 2, 5), date(2027, 2, 12))
    assert next_due(start, RENT, 7, 400_000, today) == (date(2027, 3, 5), date(2027, 3, 12))


def test_next_due_skips_months_already_past_their_deadline():
    start = date(2027, 1, 5)
    # On the deadline itself the month can still be paid without a fee.
    assert next_due(start, RENT, 7, 0, date(2027, 1, 12)) == (date(2027, 1, 5), date(2027, 1, 12))
    assert next_due(start, RENT, 7, 0, date(2027, 1, 13)) == (date(2027, 2, 5), date(2027, 2, 12))
    # Months 1-3 are late on 20 March: the next deadline still ahead is April's.
    assert next_due(start, RENT, 7, 0, date(2027, 3, 20)) == (date(2027, 4, 5), date(2027, 4, 12))
    assert next_due(start, RENT, 7, 250_000, date(2027, 3, 20)) == (
        date(2027, 4, 5),
        date(2027, 4, 12),
    )


def test_overdue_rent_is_the_unpaid_part_of_late_months():
    start = date(2027, 1, 5)
    today = date(2027, 3, 20)
    assert overdue_rent(late_month_indices(start, RENT, 7, 0, today), RENT, 0) == 600_000
    late = late_month_indices(start, RENT, 7, 250_000, today)
    assert late == [2, 3]
    assert overdue_rent(late, RENT, 250_000) == 150_000 + 200_000
    assert overdue_rent([], RENT, 0) == 0
    # A month due but still inside its grace period is not overdue.
    feb = date(2027, 2, 6)
    assert overdue_rent(late_month_indices(start, RENT, 7, 200_000, feb), RENT, 200_000) == 0


def test_fee_candidates_respect_fees_from_and_charged():
    start = date(2027, 1, 5)
    today = date(2027, 3, 20)
    assert fee_candidates(start, 7, start, today, set()) == [1, 2, 3]
    assert fee_candidates(start, 7, start, today, {1}) == [2, 3]
    assert fee_candidates(start, 7, date(2027, 2, 12), today, set()) == [2, 3]
    assert fee_candidates(start, 7, date(2027, 2, 13), today, set()) == [3]


# ---- terms ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "bps"),
    [
        ("5", 500),
        ("5.0", 500),
        ("5.00", 500),
        ("0.01", 1),
        ("0", 0),
        ("25.00", 2500),
        ("12.5", 1250),
        (" 7.25 ", 725),
    ],
)
def test_parse_fee_pct(raw, bps):
    assert parse_fee_pct(raw) == bps


@pytest.mark.parametrize("raw", ["25.01", "30", "-1", "5.001", "abc", "", "1e1", "100"])
def test_parse_fee_pct_rejects(raw):
    with pytest.raises(InvalidTerms):
        parse_fee_pct(raw)


def test_format_fee_pct():
    assert format_fee_pct(500) == "5.00"
    assert format_fee_pct(1) == "0.01"
    assert format_fee_pct(2500) == "25.00"
    assert format_fee_pct(0) == "0.00"


def test_validate_late_terms_bounds():
    validate_late_terms(0, 0, 1)
    validate_late_terms(28, 2500, 12)
    for args in [
        (-1, 500, 3),
        (29, 500, 3),
        (7, 2501, 3),
        (7, -1, 3),
        (7, 500, 0),
        (7, 500, 13),
        (7.0, 500, 3),
    ]:
        with pytest.raises(InvalidTerms):
            validate_late_terms(*args)


def test_validate_reason():
    assert validate_reason("  moved out ") == "moved out"
    for bad in ["", "ab", "  a ", "x" * 501]:
        with pytest.raises(InvalidTerms):
            validate_reason(bad)


# ---- fees ----------------------------------------------------------------------------------


def test_late_fee_rounds_down():
    assert late_fee(200_000, 500) == 10_000
    assert late_fee(150_000, 500) == 7_500
    assert late_fee(1, 500) == 0
    assert late_fee(199_999, 333) == 199_999 * 333 // 10_000
    assert late_fee(200_000, 0) == 0
    assert late_fee(9_000_000_000_000_000, 2500) == 2_250_000_000_000_000


# ---- fee-first split -----------------------------------------------------------------------


def test_split_covers_fees_first():
    assert split(300_000, 200_000, 60_000_000, 10_000) == SplitParts(200_000, 90_000, 0, 10_000)
    assert split(6_000, 200_000, 60_000_000, 10_000) == SplitParts(0, 0, 0, 6_000)
    assert split(100_000, 200_000, 60_000_000, 10_000) == SplitParts(90_000, 0, 0, 10_000)
    assert split(50_000, 0, 0, 10_000) == SplitParts(0, 0, 40_000, 10_000)
    with pytest.raises(ValueError):
        split(100, 0, 0, -1)


def test_randomized_fee_rent_equity_reconciliation():
    """SC-001/002: fee + rent + equity + unapplied always equals what was paid."""
    rng = random.Random(5005)  # noqa: S311 - deterministic test data
    for _ in range(500):
        price, rent = rng.randint(1_000_000, 50_000_000), rng.randint(10_000, 500_000)
        fees_charged = fees_paid = rent_due = rent_paid = equity = paid = unapplied = 0
        for _ in range(rng.randint(1, 30)):
            if rng.random() < 0.3:
                rent_due += rent
            if rng.random() < 0.2:
                fees_charged += late_fee(rng.randint(1, rent), rng.randint(0, 2500))
            amount = rng.randint(1, 3 * rent)
            paid += amount
            parts = split(amount, rent_due - rent_paid, price - equity, fees_charged - fees_paid)
            assert parts.fee + parts.rent + parts.equity + parts.unapplied == amount
            fees_paid += parts.fee
            rent_paid += parts.rent
            equity += parts.equity
            unapplied += parts.unapplied
            assert fees_paid <= fees_charged and rent_paid <= rent_due and equity <= price
        assert fees_paid + rent_paid + equity + unapplied == paid
