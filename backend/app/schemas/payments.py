"""Payments API shapes. Money is whole shillings plus currency (constitution II)."""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.domain.payments import Outcome, PaymentStatus
from app.schemas.ledger import Amount, Description, Money

PhoneIn = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
ControlNumberIn = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
]
TxnId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9._-]{1,50}$")]


class IssueControlNumberIn(BaseModel):
    phone: PhoneIn


class ControlNumberOut(BaseModel):
    id: uuid.UUID
    number: str
    tenant_user_id: uuid.UUID
    tenant_name: str
    receipts_account_id: uuid.UUID
    receipts_account_code: str
    is_active: bool
    created_at: datetime


class PaymentEventOut(BaseModel):
    id: uuid.UUID
    provider: str
    provider_txn_id: str
    control_number_raw: str | None
    amount: Money | None
    payer_masked: str
    provider_paid_at: datetime | None
    received_at: datetime
    status: PaymentStatus
    reject_reason: str | None
    tenant_user_id: uuid.UUID | None
    entry_no: int | None
    allocation_entry_no: int | None
    split_entry_no: int | None = None


class PaymentEventPage(BaseModel):
    items: list[PaymentEventOut]
    total: int
    limit: int
    offset: int
    simulator_enabled: bool = False


class IngestResult(BaseModel):
    event_id: uuid.UUID | None
    outcome: Outcome
    duplicate: bool
    mismatch: bool
    entry_no: int | None
    split_entry_no: int | None = None
    chama_name: str | None = None  # phase 007: set when the number belongs to a Chama


class AllocateIn(BaseModel):
    tenant_phone: PhoneIn
    note: Description


class SimulateIn(BaseModel):
    control_number: ControlNumberIn
    amount: Amount
    transaction_id: TxnId | None = Field(default=None)
