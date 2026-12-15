import uuid

import pytest

from app.domain.ledger import (
    MAX_AMOUNT,
    AccountType,
    LedgerRuleError,
    Line,
    Side,
    mirror,
    payload_key,
    signed_balance,
    validate_lines,
)

A, B = uuid.uuid4(), uuid.uuid4()


def lines(*specs: tuple[uuid.UUID, str, object]) -> list[Line]:
    return [Line(acc, Side(side), amount) for acc, side, amount in specs]  # type: ignore[arg-type]


def test_balanced_entry_passes() -> None:
    validate_lines(lines((A, "D", 150_000), (B, "C", 100_000), (B, "C", 50_000)))


def test_unbalanced_entry_fails_with_totals() -> None:
    with pytest.raises(LedgerRuleError, match=r"Debits \(150000\) must equal credits \(140000\)"):
        validate_lines(lines((A, "D", 150_000), (B, "C", 140_000)))


def test_line_count_limits() -> None:
    with pytest.raises(LedgerRuleError, match="at least 2"):
        validate_lines(lines((A, "D", 100)))
    many = lines(*[(A, "D", 1)] * 25, *[(B, "C", 1)] * 26)
    with pytest.raises(LedgerRuleError, match="at most 50"):
        validate_lines(many)


@pytest.mark.parametrize("bad", [0, -5, 1.5, 100.0, True, "100", MAX_AMOUNT + 1])
def test_bad_amounts_rejected(bad: object) -> None:
    with pytest.raises(LedgerRuleError):
        validate_lines(lines((A, "D", bad), (B, "C", bad)))


def test_max_amount_is_exact() -> None:
    validate_lines(lines((A, "D", MAX_AMOUNT), (B, "C", MAX_AMOUNT)))


@pytest.mark.parametrize(
    ("account_type", "expected"),
    [
        (AccountType.ASSET, 70),
        (AccountType.EXPENSE, 70),
        (AccountType.LIABILITY, -70),
        (AccountType.EQUITY, -70),
        (AccountType.INCOME, -70),
    ],
)
def test_signed_balance_follows_normal_side(account_type: AccountType, expected: int) -> None:
    assert signed_balance(account_type, debits=100, credits=30) == expected


def test_mirror_swaps_sides_and_keeps_amounts() -> None:
    original = lines((A, "D", 500), (B, "C", 500))
    assert mirror(original) == lines((A, "C", 500), (B, "D", 500))
    validate_lines(mirror(original))


def test_payload_key_ignores_line_order_and_whitespace() -> None:
    one = payload_key(" Rent ", lines((A, "D", 5), (B, "C", 5)))
    two = payload_key("Rent", lines((B, "C", 5), (A, "D", 5)))
    assert one == two
    assert one != payload_key("Rent", lines((A, "D", 6), (B, "C", 6)))
