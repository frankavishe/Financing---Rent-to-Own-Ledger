"""Ledger API shapes.

Money is always whole shillings plus an explicit currency (constitution II).
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt, StringConstraints

from app.domain.ledger import CURRENCY, MAX_AMOUNT, MAX_LINES, MIN_LINES, AccountType, Side

Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
Reference = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
AccountCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$", max_length=32
    ),
]
AccountName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=120)]
Amount = Annotated[StrictInt, Field(gt=0, le=MAX_AMOUNT)]


class Money(BaseModel):
    amount: int
    currency: Literal["TZS"] = CURRENCY

    @classmethod
    def tzs(cls, amount: int) -> "Money":
        return cls(amount=amount)


# ---- accounts ------------------------------------------------------------------------------


class AccountIn(BaseModel):
    code: AccountCode
    name: AccountName
    type: AccountType
    owner_user_id: uuid.UUID | None = None


class AccountOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    type: AccountType
    currency: Literal["TZS"]
    owner_user_id: uuid.UUID | None
    is_active: bool
    created_at: datetime
    balance: Money


# ---- entries -------------------------------------------------------------------------------


class LineIn(BaseModel):
    account_id: uuid.UUID
    side: Side
    amount: Amount


class EntryIn(BaseModel):
    description: Description
    reference: Reference
    lines: list[LineIn] = Field(min_length=MIN_LINES, max_length=MAX_LINES)


class ReverseIn(BaseModel):
    reason: Description


class PostingOut(BaseModel):
    account_id: uuid.UUID
    account_code: str
    account_name: str
    side: Side
    amount: Money


class EntryOut(BaseModel):
    id: uuid.UUID
    entry_no: int
    posted_at: datetime
    description: str
    source_type: str
    source_ref: str
    reverses_entry_id: uuid.UUID | None
    reversed_by_entry_id: uuid.UUID | None
    actor_type: str
    actor_id: uuid.UUID | None
    total: Money
    postings: list[PostingOut]


class EntryPage(BaseModel):
    items: list[EntryOut]
    total: int
    limit: int
    offset: int


# ---- statements & trial balance ------------------------------------------------------------


class StatementLine(BaseModel):
    entry_id: uuid.UUID
    entry_no: int
    posted_at: datetime
    description: str
    side: Side
    amount: Money
    running_balance: Money


class StatementOut(BaseModel):
    account: AccountOut
    lines: list[StatementLine]
    total_lines: int
    limit: int
    offset: int


class TrialBalanceRow(BaseModel):
    account_id: uuid.UUID
    code: str
    name: str
    type: AccountType
    debits: Money
    credits: Money
    balance: Money


class TrialBalanceOut(BaseModel):
    rows: list[TrialBalanceRow]
    total_debits: Money
    total_credits: Money
    balanced: bool
