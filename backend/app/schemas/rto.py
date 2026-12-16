"""Rent-to-own API shapes. Money is whole shillings plus currency; percentages are strings."""

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, StrictInt, StringConstraints

from app.domain.ledger import MAX_AMOUNT
from app.schemas.ledger import Money
from app.schemas.payments import PhoneIn

PropertyLabel = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=120)
]
TermAmount = Annotated[StrictInt, Field(gt=0, le=MAX_AMOUNT)]


class CreateAgreementIn(BaseModel):
    tenant_phone: PhoneIn
    landlord_phone: PhoneIn
    property_label: PropertyLabel
    purchase_price: TermAmount
    monthly_rent: TermAmount
    start_date: date


class PartyOut(BaseModel):
    """Names only: phone numbers never leave the API for other parties."""

    user_id: uuid.UUID
    name: str


class AgreementSummary(BaseModel):
    id: uuid.UUID
    property_label: str
    tenant: PartyOut
    landlord: PartyOut
    purchase_price: Money
    monthly_rent: Money
    start_date: date
    is_active: bool
    created_at: datetime
    escrow_account_code: str
    rent_payable_account_code: str
    equity: Money
    remaining: Money
    ownership_pct: str
    rent_applied: Money
    months_due: int
    rent_owed_now: Money
    unapplied_credit: Money


class SplitOut(BaseModel):
    id: uuid.UUID
    kind: Literal["payment", "apply"]
    created_at: datetime
    entry_no: int
    payment_event_id: uuid.UUID | None
    provider_txn_id: str | None
    source_amount: Money
    rent: Money
    equity: Money
    unapplied: Money
    reversed: bool


class AgreementDetail(AgreementSummary):
    splits: list[SplitOut]


class AgreementPage(BaseModel):
    items: list[AgreementSummary]
    total: int
    limit: int
    offset: int


class LandlordAgreements(BaseModel):
    items: list[AgreementSummary]
