"""Chama escrow API shapes (contracts/api.md). Phone numbers never appear in responses;
payout destinations appear only for platform admins (the field is omitted otherwise)."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StrictInt, model_serializer

from app.domain.ledger import MAX_AMOUNT
from app.schemas.ledger import Money
from app.schemas.payments import PhoneIn
from app.schemas.rto import PartyOut

Amount = Annotated[StrictInt, Field(gt=0, le=MAX_AMOUNT)]
# Lengths are checked (after trimming) by the domain rules, so the 422 reads well.
FreeText = Annotated[str, Field(max_length=2000)]
PayeeKind = Literal["land_seller", "surveyor"]
DestinationKind = Literal["mobile_money", "bank_account"]
PayeeStatus = Literal["unverified", "verified", "revoked"]
RequestStatusOut = Literal["pending", "executed", "rejected", "expired", "cancelled"]
MyRole = Literal["requester", "can_decide", "decided", "none"]


# ---- outputs -------------------------------------------------------------------------------


class PayeeOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: PayeeKind
    destination_kind: DestinationKind
    destination_masked: str
    status: PayeeStatus
    destination: str | None = None  # platform admins only

    @model_serializer(mode="wrap")
    def _omit_destination(self, handler) -> dict[str, Any]:
        data = handler(self)
        if data.get("destination") is None:
            data.pop("destination", None)
        return data


class PayeeRefOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: PayeeKind
    status: PayeeStatus


class DecisionOut(BaseModel):
    admin: PartyOut
    decision: Literal["approve", "reject"]
    reason: str | None
    decided_at: datetime


class RequestOut(BaseModel):
    id: uuid.UUID
    payee: PayeeRefOut
    amount: Money
    purpose: str
    requested_by: PartyOut
    created_at: datetime
    expires_at: datetime
    status: RequestStatusOut
    close_reason: str | None
    closed_at: datetime | None
    approvals: int
    quorum: int
    eligible_admins: int
    decisions: list[DecisionOut]
    entry_no: int | None
    my_role: MyRole


class DepositOut(BaseModel):
    id: uuid.UUID
    amount: Money
    via: Literal["receipt", "allocation"]
    provider_txn_id: str
    received_at: datetime
    entry_no: int


class MyMembershipOut(BaseModel):
    control_number: str | None
    contribution: Money
    deposits: list[DepositOut]


class MemberRowOut(BaseModel):
    user_id: uuid.UUID
    name: str
    contribution: Money
    joined_at: datetime
    removed_at: datetime | None


class ChamaSummary(BaseModel):
    id: uuid.UUID
    name: str
    quorum: int
    admin_count: int
    member_count: int
    pool_balance: Money
    available: Money
    is_admin: bool
    is_member: bool


class ChamaDetail(ChamaSummary):
    reserved: Money
    total_disbursed: Money
    admins: list[PartyOut]
    my_membership: MyMembershipOut | None
    members: list[MemberRowOut] | None
    requests: list[RequestOut]


class OtpSentOut(BaseModel):
    sent_to: str
    expires_at: datetime


class SmsOut(BaseModel):
    to_masked: str
    to_name: str
    message: str
    sent_at: datetime


# ---- inputs --------------------------------------------------------------------------------


class CreateChamaIn(BaseModel):
    name: FreeText
    admin_phones: list[PhoneIn] = Field(min_length=1, max_length=50)
    quorum: StrictInt


class PhoneBody(BaseModel):
    phone: PhoneIn


class QuorumIn(BaseModel):
    quorum: StrictInt


class CreateRequestIn(BaseModel):
    payee_id: uuid.UUID
    amount: Amount
    purpose: FreeText


class CodeIn(BaseModel):
    code: Annotated[str, Field(max_length=32)]


class RejectIn(CodeIn):
    reason: FreeText


class CreatePayeeIn(BaseModel):
    name: FreeText
    kind: PayeeKind
    destination_kind: DestinationKind
    destination: Annotated[str, Field(max_length=64)]


class RevokeIn(BaseModel):
    reason: FreeText


class AllocateChamaIn(BaseModel):
    chama_id: uuid.UUID
    user_id: uuid.UUID
    note: Annotated[str, Field(max_length=2000)]
