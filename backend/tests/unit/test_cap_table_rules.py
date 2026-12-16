"""Pure co-buying rules: the cap, equity shares (rounded down) and largest-remainder returns."""

import random
from decimal import Decimal
from fractions import Fraction

import pytest

from app.domain.rto import (
    MAX_CO_BUYERS,
    InvalidTerms,
    largest_remainder,
    ownership_pct,
    share_pct,
    validate_reason,
)

# ---- US1: the cap and removal reasons ------------------------------------------------------


def test_at_most_ten_co_buyers() -> None:
    assert MAX_CO_BUYERS == 10


@pytest.mark.parametrize("reason", ["", "  ", "ab", "x" * 501])
def test_removal_reason_must_be_3_to_500(reason: str) -> None:
    with pytest.raises(InvalidTerms):
        validate_reason(reason)


def test_removal_reason_is_trimmed() -> None:
    assert validate_reason("  Added by mistake ") == "Added by mistake"


# ---- US3: shares ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("part", "whole", "expected"),
    [
        (300, 400, "75.00"),
        (100, 400, "25.00"),
        (1, 3, "33.33"),
        (2, 3, "66.66"),  # rounded down, never up
        (0, 0, "0.00"),
        (0, 5, "0.00"),
        (7, 7, "100.00"),
        (1_500_000, 2_000_000, "75.00"),
    ],
)
def test_share_pct(part: int, whole: int, expected: str) -> None:
    assert share_pct(part, whole) == Decimal(expected)


def test_ownership_pct_unchanged_by_refactor() -> None:
    assert ownership_pct(300_000, 60_000_000) == Decimal("0.50")
    assert ownership_pct(100_000, 60_000_000) == Decimal("0.16")
    assert ownership_pct(400_000, 60_000_000) == Decimal("0.66")
    assert ownership_pct(0, 60_000_000) == Decimal("0.00")
    assert ownership_pct(70_000_000, 60_000_000) == Decimal("100.00")
    with pytest.raises(ValueError):
        ownership_pct(1, 0)


# ---- US4: largest remainder ----------------------------------------------------------------


def test_spec_example() -> None:
    assert largest_remainder(1_370_000, [1_500_000, 500_000], [0, 1]) == [1_027_500, 342_500]


def test_leftover_goes_to_largest_remainder_ties_to_earliest() -> None:
    assert largest_remainder(10, [1, 1, 1], [0, 1, 2]) == [4, 3, 3]
    assert largest_remainder(10, [1, 1, 1], [2, 0, 1]) == [3, 4, 3]
    assert largest_remainder(11, [1, 1, 1], [0, 1, 2]) == [4, 4, 3]
    assert largest_remainder(5, [3, 1], [1, 0]) == [4, 1]  # 3.75 / 1.25 -> remainder to 3.75


def test_zero_weights_get_nothing() -> None:
    assert largest_remainder(10, [0, 5, 0, 5], [0, 1, 2, 3]) == [0, 5, 0, 5]
    assert largest_remainder(7, [0, 1, 1], [0, 1, 2]) == [0, 4, 3]


def test_all_zero_weights_go_to_the_lead() -> None:
    assert largest_remainder(9, [0, 0, 0], [1, 0, 2]) == [0, 9, 0]
    assert largest_remainder(0, [0, 0], [0, 1]) == [0, 0]
    assert largest_remainder(0, [3, 1], [0, 1]) == [0, 0]


@pytest.mark.parametrize(("total", "weights"), [(-1, [1]), (5, [1, -1])])
def test_negative_input_is_refused(total: int, weights: list[int]) -> None:
    with pytest.raises(ValueError):
        largest_remainder(total, weights, list(range(len(weights))))


def test_randomized_parts_are_exact_and_within_one() -> None:
    rng = random.Random(6006)  # noqa: S311 - seeded test data, not crypto
    for _ in range(2_000):
        n = rng.randint(1, 10)
        weights = [rng.choice([0, rng.randint(1, 10**9)]) for _ in range(n)]
        total = rng.randint(0, 10**10)
        order = rng.sample(range(n), n)
        parts = largest_remainder(total, weights, order)
        assert sum(parts) == total
        whole = sum(weights)
        for w, part in zip(weights, parts, strict=True):
            if whole == 0:
                continue
            exact = Fraction(total * w, whole)
            assert abs(part - exact) < 1
            if w == 0:
                assert part == 0
