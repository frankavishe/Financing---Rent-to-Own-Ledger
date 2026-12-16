"""Rent-to-own API (`/rto`). Responses name the parties but never include phone numbers."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.db.session import get_db
from app.domain import rto as rules
from app.domain.phone import normalize_tz_phone
from app.domain.roles import Role
from app.domain.rto import InvalidTerms
from app.models.rto import RtoAgreement, RtoAgreementEnding
from app.models.user import User
from app.schemas.ledger import Money
from app.schemas.rto import (
    AgreementDetail,
    AgreementPage,
    AgreementSummary,
    CreateAgreementIn,
    EndAgreementIn,
    EndingOut,
    LandlordAgreements,
    LateCheckOut,
    LateFeeOut,
    PartyOut,
    SplitOut,
    Status,
)
from app.services import rto as rto_service
from app.services import users as user_service

router = APIRouter(prefix="/rto", tags=["rent-to-own"])

require_admin = require_roles(Role.PLATFORM_ADMIN)
require_landlord = require_roles(Role.LANDLORD)

_422 = status.HTTP_422_UNPROCESSABLE_CONTENT
_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agreement not found")


# ---- mapping -------------------------------------------------------------------------------


def _party(user: User) -> PartyOut:
    return PartyOut(user_id=user.id, name=user.full_name)


def _ending(ending: RtoAgreementEnding | None, show_reason: bool) -> EndingOut | None:
    if ending is None:
        return None
    return EndingOut(
        outcome=ending.outcome,
        reason=ending.reason if show_reason else None,
        ended_at=ending.created_at,
        ended_by=_party(ending.actor) if ending.actor else None,
        escrow_balance=Money.tzs(ending.escrow_balance),
        rent_owed=Money.tzs(ending.rent_owed),
        fees_owed=Money.tzs(ending.fees_owed),
        to_landlord=Money.tzs(ending.to_landlord),
        to_tenant=Money.tzs(ending.to_tenant),
        shortfall=Money.tzs(ending.shortfall),
        entry_no=ending.journal_entry.entry_no if ending.journal_entry else None,
    )


def _is_admin(user: User | None) -> bool:
    return user is not None and Role.PLATFORM_ADMIN.value in user.roles


def _summary(
    db: Session, agreement: RtoAgreement, now: datetime, viewer: User | None = None
) -> AgreementSummary:
    f = rto_service.agreement_figures(db, agreement, now)
    # The ending reason is admin text: shown to admins and to the tenant it concerns.
    show_reason = _is_admin(viewer) or (
        viewer is not None and viewer.id == agreement.tenant_user_id
    )
    return AgreementSummary(
        id=agreement.id,
        property_label=agreement.property_label,
        tenant=_party(agreement.tenant),
        landlord=_party(agreement.landlord),
        purchase_price=Money.tzs(agreement.purchase_price),
        monthly_rent=Money.tzs(agreement.monthly_rent),
        start_date=agreement.start_date,
        is_active=agreement.is_active,
        created_at=agreement.created_at,
        escrow_account_code=agreement.escrow_account.code,
        rent_payable_account_code=agreement.rent_payable_account.code,
        equity=Money.tzs(f.equity),
        remaining=Money.tzs(f.remaining),
        ownership_pct=f"{f.ownership_pct:.2f}",
        rent_applied=Money.tzs(f.rent_applied),
        months_due=f.months_due,
        rent_owed_now=Money.tzs(f.rent_owed_now),
        unapplied_credit=Money.tzs(f.unapplied_credit),
        grace_days=agreement.grace_days,
        late_fee_pct=rules.format_fee_pct(agreement.late_fee_bps),
        default_after_months=agreement.default_after_months,
        status=f.status,
        late_months=f.late_months,
        days_late=f.days_late,
        fees_owed=Money.tzs(f.fees_owed),
        next_due_date=f.next_due_date,
        next_grace_deadline=f.next_grace_deadline,
        paid_to_landlord=Money.tzs(f.paid_to_landlord),
        overdue_amount=Money.tzs(f.overdue_amount),
        ending=_ending(agreement.ending, show_reason),
    )


def _split_out(view: rto_service.SplitView) -> SplitOut:
    s = view.split
    return SplitOut(
        id=s.id,
        kind=s.kind,
        created_at=s.created_at,
        effective_at=s.effective_at,
        entry_no=view.entry_no,
        payment_event_id=s.payment_event_id,
        provider_txn_id=view.provider_txn_id,
        source_amount=Money.tzs(s.source_amount),
        fee=Money.tzs(view.fee),
        rent=Money.tzs(view.rent),
        equity=Money.tzs(view.equity),
        unapplied=Money.tzs(view.unapplied),
        reversed=view.reversed,
    )


def _fee_out(fee) -> LateFeeOut:
    return LateFeeOut(
        id=fee.id,
        month_index=fee.month_index,
        due_date=fee.due_date,
        grace_deadline=fee.grace_deadline,
        unpaid_at_deadline=Money.tzs(fee.unpaid_at_deadline),
        late_fee_pct=rules.format_fee_pct(fee.bps),
        amount=Money.tzs(fee.amount),
        trigger=fee.trigger,
        created_at=fee.created_at,
    )


def _detail(db: Session, agreement: RtoAgreement, viewer: User | None = None) -> AgreementDetail:
    summary = _summary(db, agreement, datetime.now(UTC), viewer)
    splits = [_split_out(v) for v in rto_service.split_history(db, agreement)]
    fees = [_fee_out(f) for f in rto_service.late_fee_history(db, agreement)]
    return AgreementDetail(**summary.model_dump(), splits=splits, late_fees=fees)


def _user_by_phone(db: Session, raw_phone: str, missing: str) -> User:
    try:
        phone = normalize_tz_phone(raw_phone)
    except ValueError as exc:
        raise HTTPException(status_code=_422, detail=str(exc)) from None
    user = user_service.get_by_phone(db, phone)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=missing)
    return user


# ---- admin: agreements ---------------------------------------------------------------------


@router.post("/agreements", response_model=AgreementDetail, status_code=status.HTTP_201_CREATED)
def create_agreement(
    body: CreateAgreementIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AgreementDetail:
    tenant = _user_by_phone(db, body.tenant_phone, "Tenant not found")
    landlord = _user_by_phone(db, body.landlord_phone, "Landlord not found")
    try:
        fee_bps = (
            rules.DEFAULT_FEE_BPS
            if body.late_fee_pct is None
            else rules.parse_fee_pct(body.late_fee_pct)
        )
        agreement = rto_service.create_agreement(
            db,
            tenant=tenant,
            landlord=landlord,
            property_label=body.property_label,
            purchase_price=body.purchase_price,
            monthly_rent=body.monthly_rent,
            start_date=body.start_date,
            actor_type="user",
            actor_id=admin.id,
            grace_days=(rules.DEFAULT_GRACE_DAYS if body.grace_days is None else body.grace_days),
            late_fee_bps=fee_bps,
            default_after_months=(
                rules.DEFAULT_AFTER_MONTHS
                if body.default_after_months is None
                else body.default_after_months
            ),
        )
    except InvalidTerms as exc:
        raise HTTPException(status_code=_422, detail=str(exc)) from None
    except rto_service.SamePartyError:
        raise HTTPException(status_code=_422, detail="Tenant and landlord must differ") from None
    except rto_service.NotATenantError:
        raise HTTPException(status_code=_422, detail="User is not a tenant") from None
    except rto_service.NotALandlordError:
        raise HTTPException(status_code=_422, detail="User is not a landlord") from None
    except rto_service.AgreementExistsError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Tenant already has an active agreement"
        ) from None
    return _detail(db, agreement, admin)


@router.get("/agreements", response_model=AgreementPage)
def list_agreements(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    status_filter: Status | None = Query(None, alias="status"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AgreementPage:
    now = datetime.now(UTC)
    items, total = rto_service.list_agreements(
        db, limit=limit, offset=offset, status=status_filter, now=now
    )
    return AgreementPage(
        items=[_summary(db, a, now, admin) for a in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("/late-check", response_model=LateCheckOut)
def late_check(admin: User = Depends(require_admin), db: Session = Depends(get_db)) -> LateCheckOut:
    result = rto_service.assess_all(db, trigger="check", actor_type="user", actor_id=admin.id)
    return LateCheckOut(
        agreements_checked=result.agreements_checked,
        fees_charged=result.fees_charged,
        fee_total=Money.tzs(result.fee_total),
    )


# ---- tenant ("My home") — declared before /{agreement_id} ---------------------------------


@router.get("/agreements/me", response_model=AgreementDetail)
def my_agreement(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> AgreementDetail:
    agreement = rto_service.my_agreement(db, user)
    if agreement is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No rent-to-own agreement"
        )
    return _detail(db, agreement, user)


@router.get("/agreements/me/last", response_model=AgreementDetail)
def my_last_agreement(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> AgreementDetail:
    """The caller's most recent agreement as tenant, active or ended (shows the outcome)."""
    agreement = rto_service.last_agreement(db, user)
    if agreement is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No rent-to-own agreement"
        )
    return _detail(db, agreement, user)


@router.get("/agreements/{agreement_id}", response_model=AgreementDetail)
def get_agreement(
    agreement_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AgreementDetail:
    agreement = rto_service.visible_agreement(db, agreement_id, user)
    if agreement is None:
        raise _NOT_FOUND
    return _detail(db, agreement, user)


@router.post("/agreements/{agreement_id}/end", response_model=AgreementDetail)
def end_agreement(
    agreement_id: uuid.UUID,
    body: EndAgreementIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AgreementDetail:
    try:
        rto_service.end_agreement(
            db,
            agreement_id=agreement_id,
            outcome=body.outcome,
            reason=body.reason,
            actor_type="user",
            actor_id=admin.id,
        )
    except InvalidTerms as exc:
        raise HTTPException(status_code=_422, detail=str(exc)) from None
    except rto_service.AgreementNotFoundError:
        raise _NOT_FOUND from None
    except rto_service.AgreementEndedError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Agreement has already ended"
        ) from None
    except rto_service.NotInDefaultError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Agreement is not in default"
        ) from None
    agreement = rto_service.get_agreement(db, agreement_id)
    assert agreement is not None  # noqa: S101 - just ended
    return _detail(db, agreement, admin)


@router.post(
    "/agreements/{agreement_id}/apply-credit",
    response_model=SplitOut,
    status_code=status.HTTP_201_CREATED,
)
def apply_credit(
    agreement_id: uuid.UUID,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> SplitOut:
    try:
        record = rto_service.apply_unapplied(
            db, agreement_id=agreement_id, actor_type="user", actor_id=admin.id
        )
    except rto_service.AgreementNotFoundError:
        raise _NOT_FOUND from None
    except rto_service.AgreementInactiveError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Agreement is not active"
        ) from None
    except rto_service.NoUnappliedCreditError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="No unapplied credit"
        ) from None
    except rto_service.NothingToApplyError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Nothing to apply: no rent owed and equity is full",
        ) from None
    agreement = rto_service.get_agreement(db, agreement_id)
    assert agreement is not None  # noqa: S101 - just locked and split
    return _split_out(rto_service.split_views(db, agreement, [record])[0])


# ---- landlord ------------------------------------------------------------------------------


@router.get("/landlord/agreements", response_model=LandlordAgreements)
def landlord_agreements(
    landlord: User = Depends(require_landlord), db: Session = Depends(get_db)
) -> LandlordAgreements:
    now = datetime.now(UTC)
    return LandlordAgreements(
        items=[
            _summary(db, a, now, landlord) for a in rto_service.landlord_agreements(db, landlord)
        ]
    )
