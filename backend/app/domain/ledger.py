"""Pure double-entry rules. No database access here; the DB enforces the same invariants."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

CURRENCY = "TZS"
MIN_LINES = 2
MAX_LINES = 50
# Kept below 2**53 so every amount is exact in JavaScript clients.
MAX_AMOUNT = 9_000_000_000_000_000


class AccountType(StrEnum):
    ASSET = "asset"
    LIABILITY = "liability"
    EQUITY = "equity"
    INCOME = "income"
    EXPENSE = "expense"


class Side(StrEnum):
    DEBIT = "D"
    CREDIT = "C"


class SourceType(StrEnum):
    MANUAL_ADJUSTMENT = "manual_adjustment"
    REVERSAL = "reversal"
    MOBILE_MONEY_RECEIPT = "mobile_money_receipt"
    SUSPENSE_ALLOCATION = "suspense_allocation"
    RTO_SPLIT = "rto_split"
    RTO_SETTLEMENT = "rto_settlement"
    CHAMA_DISBURSEMENT = "chama_disbursement"


DEBIT_NORMAL: frozenset[AccountType] = frozenset({AccountType.ASSET, AccountType.EXPENSE})


class LedgerRuleError(ValueError):
    """An entry breaks a double-entry rule. The message is safe to show to users."""


@dataclass(frozen=True, slots=True)
class Line:
    account_id: uuid.UUID
    side: Side
    amount: int


def signed_balance(account_type: AccountType | str, debits: int, credits: int) -> int:
    """Balance in the account's normal direction (positive = normal)."""
    if AccountType(account_type) in DEBIT_NORMAL:
        return debits - credits
    return credits - debits


def totals(lines: Sequence[Line]) -> tuple[int, int]:
    debits = sum(line.amount for line in lines if line.side == Side.DEBIT)
    credits = sum(line.amount for line in lines if line.side == Side.CREDIT)
    return debits, credits


def validate_lines(lines: Sequence[Line]) -> None:
    if len(lines) < MIN_LINES:
        raise LedgerRuleError(f"An entry needs at least {MIN_LINES} lines")
    if len(lines) > MAX_LINES:
        raise LedgerRuleError(f"An entry can have at most {MAX_LINES} lines")
    for line in lines:
        # bool is a subclass of int; it is never a valid amount.
        if type(line.amount) is not int:
            raise LedgerRuleError("Amounts must be whole shillings")
        if not 0 < line.amount <= MAX_AMOUNT:
            raise LedgerRuleError(f"Amounts must be between 1 and {MAX_AMOUNT:,} shillings")
        if line.side not in (Side.DEBIT, Side.CREDIT):
            raise LedgerRuleError("Side must be D (debit) or C (credit)")
    debits, credits = totals(lines)
    if debits != credits:
        raise LedgerRuleError(f"Debits ({debits}) must equal credits ({credits})")


def mirror(lines: Sequence[Line]) -> list[Line]:
    """The lines of a reversing entry: same accounts and amounts, opposite sides."""
    flip = {Side.DEBIT: Side.CREDIT, Side.CREDIT: Side.DEBIT}
    return [Line(line.account_id, flip[Side(line.side)], line.amount) for line in lines]


def payload_key(description: str, lines: Sequence[Line]) -> tuple:
    """Normalized content of an entry, used to tell an idempotent replay from a conflict."""
    return (
        description.strip(),
        tuple(sorted((str(line.account_id), str(Side(line.side)), line.amount) for line in lines)),
    )
