"""Pure rent-to-own rules (constitution IV: splitting and vesting are tested first)."""

import random
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.domain.ledger import MAX_AMOUNT
from app.domain.rto import (
    InvalidTerms,
    SplitParts,
    dar_date,
    due_date,
    months_due,
    ownership_pct,
    rent_owed,
    split,
    validate_terms,
)

# ---- terms (US1) ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("price", "rent", "label", "reason"),
    [
        (0, 1, "Plot 1", "Purchase price"),
        (-5, 1, "Plot 1", "Purchase price"),
        (MAX_AMOUNT + 1, 1, "Plot 1", "Purchase price"),
        (1000, 0, "Plot 1", "Monthly rent"),
        (1000, -1, "Plot 1", "Monthly rent"),
        (1000, 1000, "Plot 1", "less than the purchase price"),
        (1000, 1001, "Plot 1", "less than the purchase price"),
        (1000, 10, "ab", "Property label"),
        (1000, 10, "x" * 121, "Property label"),
        (1000, 10, "     ", "Property label"),
        (1000.0, 10, "Plot 1", "whole shillings"),
    ],
)
def test_invalid_terms(price, rent, label, reason) -> None:
    with pytest.raises(InvalidTerms, match=reason):
        validate_terms(price, rent, label)


def test_valid_terms() -> None:
    validate_terms(60_000_000, 200_000, "  Kigamboni plot 12  ")
    validate_terms(MAX_AMOUNT, MAX_AMOUNT - 1, "abc")


# ---- due dates (US2) -----------------------------------------------------------------------


def test_due_date_clamps_to_month_end() -> None:
    start = date(2027, 1, 31)
    assert due_date(start, 2027, 2) == date(2027, 2, 28)
    assert due_date(start, 2028, 2) == date(2028, 2, 29)
    assert due_date(start, 2027, 4) == date(2027, 4, 30)
    assert due_date(date(2027, 1, 15), 2027, 6) == date(2027, 6, 15)


@pytest.mark.parametrize(
    ("as_of", "expected"),
    [
        (date(2027, 1, 14), 0),  # day before start
        (date(2027, 1, 15), 1),  # start date: first month due
        (date(2027, 2, 14), 1),  # day before next due date
        (date(2027, 2, 15), 2),  # on it
        (date(2027, 12, 31), 12),
        (date(2028, 1, 14), 12),  # across a year boundary
        (date(2028, 1, 15), 13),
    ],
)
def test_months_due(as_of: date, expected: int) -> None:
    assert months_due(date(2027, 1, 15), as_of) == expected


def test_months_due_end_of_month_start() -> None:
    start = date(2027, 1, 31)
    assert months_due(start, date(2027, 2, 27)) == 1
    assert months_due(start, date(2027, 2, 28)) == 2
    assert months_due(start, date(2027, 3, 30)) == 2
    assert months_due(start, date(2027, 3, 31)) == 3


def test_rent_owed_never_negative() -> None:
    assert rent_owed(2, 200_000, 150_000) == 250_000
    assert rent_owed(1, 200_000, 500_000) == 0
    assert rent_owed(0, 200_000, 0) == 0


# ---- split (US2) ---------------------------------------------------------------------------


def test_split_rent_first() -> None:
    assert split(500_000, 200_000, 60_000_000) == SplitParts(200_000, 300_000, 0)
    assert split(150_000, 200_000, 60_000_000) == SplitParts(150_000, 0, 0)
    assert split(500_000, 0, 60_000_000) == SplitParts(0, 500_000, 0)


def test_split_equity_capped_by_room() -> None:
    assert split(500_000, 100_000, 250_000) == SplitParts(100_000, 250_000, 150_000)
    assert split(500_000, 0, 0) == SplitParts(0, 0, 500_000)


@pytest.mark.parametrize(
    ("amount", "owed", "room"), [(0, 1, 1), (-1, 1, 1), (1, -1, 1), (1, 1, -1)]
)
def test_split_rejects_bad_inputs(amount: int, owed: int, room: int) -> None:
    with pytest.raises(ValueError):
        split(amount, owed, room)


def test_dar_date() -> None:
    assert dar_date(datetime(2026, 12, 31, 21, 0, tzinfo=UTC)) == date(2027, 1, 1)
    assert dar_date(datetime(2026, 12, 31, 20, 59, tzinfo=UTC)) == date(2026, 12, 31)


def test_split_invariants_randomized() -> None:
    """SC-001: over 1,000 random payment sequences nothing is created or lost."""
    rng = random.Random(4004)  # noqa: S311 - deterministic test data
    for _ in range(1000):
        price = rng.randint(1_000, 5_000_000)
        rent = rng.randint(1, price - 1)
        start = date(2027, 1, rng.randint(1, 28))
        applied_rent = equity = unapplied = paid = 0
        months = 0
        for _ in range(rng.randint(1, 12)):
            months += rng.randint(0, 1)
            amount = rng.randint(1, 2 * rent + price // 4)
            paid += amount
            parts = split(amount, rent_owed(months, rent, applied_rent), price - equity)
            assert parts.rent + parts.equity + parts.unapplied == amount
            assert min(parts.rent, parts.equity, parts.unapplied) >= 0
            applied_rent += parts.rent
            equity += parts.equity
            unapplied += parts.unapplied
            assert equity <= price
            assert applied_rent <= months * rent
        assert applied_rent + equity + unapplied == paid
        assert months_due(start, start) == 1


# ---- ownership (US3) -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("equity", "price", "expected"),
    [
        (0, 60_000_000, "0.00"),
        (1, 60_000_000, "0.00"),
        (300_000, 60_000_000, "0.50"),
        (480_000, 60_000_000, "0.80"),
        (59_999_999, 60_000_000, "99.99"),
        (60_000_000, 60_000_000, "100.00"),
        (70_000_000, 60_000_000, "100.00"),
        (MAX_AMOUNT // 3, MAX_AMOUNT, "33.33"),
        (MAX_AMOUNT - 1, MAX_AMOUNT, "99.99"),
    ],
)
def test_ownership_pct(equity: int, price: int, expected: str) -> None:
    pct = ownership_pct(equity, price)
    assert isinstance(pct, Decimal)
    assert str(pct) == expected
