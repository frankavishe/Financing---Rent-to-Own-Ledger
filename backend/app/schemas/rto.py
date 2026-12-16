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
Status = Literal["current", "late", "in_default", "converted", "forfeited"]
Outcome = Literal["converted", "forfeited"]


class CreateAgreementIn(BaseModel):
    tenant_phone: PhoneIn
    landlord_phone: PhoneIn
    property_label: PropertyLabel
    purchase_price: TermAmount
    monthly_rent: TermAmount
    start_date: date
    # Late terms (phase 005). Omitted -> 7 days, "5.00", 3. Bounds are checked by the domain
    # rules so the 422 carries a readable reason.
    grace_days: StrictInt | None = None
    late_fee_pct: str | None = Field(default=None, max_length=8)
    default_after_months: StrictInt | None = None


class PartyOut(BaseModel):
    """Names only: phone numbers never leave the API for other parties."""

    user_id: uuid.UUID
    name: str


class EndingReturnOut(BaseModel):
    user_id: uuid.UUID
    name: str
    amount: Money


class EndingOut(BaseModel):
    outcome: Outcome
    reason: str | None  # null for landlords: it is admin text
    ended_at: datetime
    ended_by: PartyOut | None
    escrow_balance: Money
    rent_owed: Money
    fees_owed: Money
    to_landlord: Money
    to_tenant: Money
    shortfall: Money
    entry_no: int | None
    # Admins see every return, a co-buyer only their own, landlords none (phase 006).
    returns: list[EndingReturnOut] = []


LeftReason = Literal["removed", "ended"]


class CoBuyerOut(BaseModel):
    user_id: uuid.UUID
    name: str
    is_lead: bool
    joined_at: datetime
    left_at: datetime | None
    left_reason: LeftReason | None
    unapplied_credit: Money | None = None  # admins only, for the apply-credit picker


class CapTableRowOut(BaseModel):
    user_id: uuid.UUID
    name: str
    is_lead: bool
    left_reason: LeftReason | None
    contributed: Money
    equity_share_pct: str
    property_pct: str


class CapTableOut(BaseModel):
    rows: list[CapTableRowOut]
    unattributed: Money | None
    total_contributed: Money
    total_property_pct: str
    shares_sum_below_100: bool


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
    grace_days: int
    late_fee_pct: str
    default_after_months: int
    status: Status
    late_months: int
    days_late: int
    fees_owed: Money
    next_due_date: date | None
    next_grace_deadline: date | None
    paid_to_landlord: Money  # rent + fees from splits, plus the settlement's landlord part
    overdue_amount: Money  # unpaid rent of late months plus fees owed; 0 when not late
    ending: EndingOut | None
    co_buyer_count: int  # live co-buyers; all co-buyers at ending for ended agreements


class SplitOut(BaseModel):
    id: uuid.UUID
    kind: Literal["payment", "apply"]
    created_at: datetime  # when the split was posted
    effective_at: datetime  # when the payment was received (may be back-dated)
    entry_no: int
    payment_event_id: uuid.UUID | None
    provider_txn_id: str | None
    source_amount: Money
    fee: Money
    rent: Money
    equity: Money
    unapplied: Money
    reversed: bool
    payer: PartyOut


class LateFeeOut(BaseModel):
    id: uuid.UUID
    month_index: int
    due_date: date
    grace_deadline: date
    unpaid_at_deadline: Money
    late_fee_pct: str
    amount: Money
    trigger: Literal["payment", "apply", "check", "operator", "ending"]
    created_at: datetime


class AgreementDetail(AgreementSummary):
    splits: list[SplitOut]
    late_fees: list[LateFeeOut]
    co_buyers: list[CoBuyerOut]
    cap_table: CapTableOut


class AddCoBuyerIn(BaseModel):
    phone: PhoneIn


class RemoveCoBuyerIn(BaseModel):
    reason: str = Field(max_length=2000)  # trimmed and checked (3-500) by the domain rules


class ApplyCreditIn(BaseModel):
    user_id: uuid.UUID | None = None  # omitted: the lead's credit


class EndAgreementIn(BaseModel):
    outcome: Outcome
    reason: str = Field(max_length=2000)  # trimmed and checked (3-500) by the domain rules


class LateCheckOut(BaseModel):
    agreements_checked: int
    fees_charged: int
    fee_total: Money


class AgreementPage(BaseModel):
    items: list[AgreementSummary]
    total: int
    limit: int
    offset: int


class LandlordAgreementItem(AgreementSummary):
    co_buyers: list[CoBuyerOut]
    cap_table: CapTableOut


class LandlordAgreements(BaseModel):
    items: list[LandlordAgreementItem]
