"""Rent-to-own: agreements, the rent-first split of credited payments, and derived figures.

Money moves only through `services.ledger.post_entry` (source_type rto_split). Splits never
commit on their own: they run inside the caller's transaction (payment intake, suspense
allocation or apply-credit), so a credited payment is never left durable but unsplit
(research R1). Splits for one agreement are serialized by a row lock on the agreement (R2).

Rent and equity amounts are not stored; they are read back from ledger postings (R3).

Phase 005 adds missed-payment rules: late fees are append-only obligation rows (not ledger
postings) charged once per late month, paid first by later splits; status is computed, never
stored; an agreement in default can be ended with one settlement entry (005 research R2-R6).
Phase 006 adds co-buying: an agreement has memberships (rto_co_buyers; the tenant is the lead)
and is reached through a person's live membership. Every split records its payer; a co-buyer's
contribution is the escrow credit of their non-reversed splits, and the cap table is computed
from those on read. An ending returns the escrow left to the co-buyers by largest remainder
(006 research R1-R9).

Phone numbers never reach audit details, logs or ledger descriptions (constitution VII).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain import rto as rules
from app.domain.ledger import AccountType, Line, Side, SourceType
from app.domain.roles import Role
from app.models.ledger import JournalEntry, LedgerAccount, Posting
from app.models.rto import (
    RtoAgreement,
    RtoAgreementEnding,
    RtoCoBuyer,
    RtoEndingReturn,
    RtoLateFee,
    RtoSplit,
)
from app.models.user import User
from app.services import ledger as ledger_service
from app.services.audit import ActorType, record_audit

ESCROW_PREFIX = "2200-"
RENT_PAYABLE_PREFIX = "2300-"
HISTORY_LIMIT = 200

SplitKind = str  # "payment" | "apply"


class NotATenantError(Exception):
    pass


class NotALandlordError(Exception):
    pass


class SamePartyError(Exception):
    pass


class AgreementExistsError(Exception):
    pass


class AgreementNotFoundError(Exception):
    pass


class AgreementInactiveError(Exception):
    pass


class NoUnappliedCreditError(Exception):
    pass


class NothingToApplyError(Exception):
    pass


class NotInDefaultError(Exception):
    pass


class AgreementEndedError(Exception):
    pass


class AlreadyCoBuyerError(Exception):
    pass


class CoBuyerLimitError(Exception):
    pass


class LeadRemovalError(Exception):
    pass


class ContributedError(Exception):
    pass


class NotCoBuyerError(Exception):
    pass


# ---- accounts ------------------------------------------------------------------------------


def escrow_account_code(agreement_id: uuid.UUID) -> str:
    return f"{ESCROW_PREFIX}{agreement_id.hex[:12]}"


def rent_payable_account_code(landlord_id: uuid.UUID) -> str:
    return f"{RENT_PAYABLE_PREFIX}{landlord_id.hex[:12]}"


def _ensure_account(
    db: Session,
    *,
    code: str,
    name: str,
    owner_id: uuid.UUID,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> LedgerAccount:
    """A liability account with a deterministic code, created on first use."""
    account = ledger_service.get_account_by_code(db, code)
    if account is not None:
        return account
    try:
        return ledger_service.create_account(
            db,
            code=code,
            name=name,
            type_=AccountType.LIABILITY,
            owner_user_id=owner_id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
    except ledger_service.DuplicateAccountCodeError:  # created concurrently
        account = ledger_service.get_account_by_code(db, code)
        if account is None:
            raise
        return account


def _first_name(user: User, fallback: str) -> str:
    return (user.full_name.split() or [fallback])[0][:60]


def _receipts_account(db: Session, tenant_id: uuid.UUID) -> LedgerAccount | None:
    from app.services.payments import receipts_account_code  # avoid an import cycle

    return ledger_service.get_account_by_code(db, receipts_account_code(tenant_id))


# ---- agreements ----------------------------------------------------------------------------


def _via_live_membership(user_id: uuid.UUID):
    return (
        select(RtoAgreement)
        .join(RtoCoBuyer, RtoCoBuyer.agreement_id == RtoAgreement.id)
        .where(
            RtoCoBuyer.user_id == user_id,
            RtoCoBuyer.left_at.is_(None),
            RtoAgreement.is_active.is_(True),
        )
    )


def live_membership(
    db: Session, user_id: uuid.UUID, agreement_id: uuid.UUID | None = None
) -> RtoCoBuyer | None:
    """`user_id`'s live membership (of `agreement_id`, when given), read fresh."""
    query = select(RtoCoBuyer).where(RtoCoBuyer.user_id == user_id, RtoCoBuyer.left_at.is_(None))
    if agreement_id is not None:
        query = query.where(RtoCoBuyer.agreement_id == agreement_id)
    return db.scalars(query.execution_options(populate_existing=True)).one_or_none()


def live_co_buyer_count(db: Session, agreement_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(RtoCoBuyer)
            .where(RtoCoBuyer.agreement_id == agreement_id, RtoCoBuyer.left_at.is_(None))
        )
        or 0
    )


def active_agreement(db: Session, user_id: uuid.UUID) -> RtoAgreement | None:
    """The active agreement `user_id` is a live co-buyer of (006 research R6)."""
    return db.scalars(_via_live_membership(user_id)).one_or_none()


def active_agreement_for_update(db: Session, user_id: uuid.UUID) -> RtoAgreement | None:
    """The person's active agreement, row-locked until the transaction ends (004 R2, 006 R6).

    The membership is re-read once the lock is held: someone removed while we waited for it
    gets None, so their payment stays unsplit.
    """
    agreement = db.scalars(
        _via_live_membership(user_id)
        .with_for_update(of=RtoAgreement)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if agreement is None or not agreement.is_active:
        return None
    if live_membership(db, user_id, agreement.id) is None:
        return None
    return agreement


def _agreement_for_update(db: Session, agreement_id: uuid.UUID) -> RtoAgreement | None:
    return db.scalars(
        select(RtoAgreement)
        .where(RtoAgreement.id == agreement_id)
        .with_for_update(of=RtoAgreement)
        .execution_options(populate_existing=True)
    ).one_or_none()


def get_agreement(db: Session, agreement_id: uuid.UUID) -> RtoAgreement | None:
    return db.get(RtoAgreement, agreement_id)


def create_agreement(
    db: Session,
    *,
    tenant: User,
    landlord: User,
    property_label: str,
    purchase_price: int,
    monthly_rent: int,
    start_date: date,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    grace_days: int = rules.DEFAULT_GRACE_DAYS,
    late_fee_bps: int = rules.DEFAULT_FEE_BPS,
    default_after_months: int = rules.DEFAULT_AFTER_MONTHS,
) -> RtoAgreement:
    """Create an agreement with immutable terms plus its escrow and rent payable accounts.

    Raises InvalidTerms, SamePartyError, NotATenantError, NotALandlordError or
    AgreementExistsError.
    """
    property_label = property_label.strip()
    rules.validate_terms(purchase_price, monthly_rent, property_label)
    rules.validate_late_terms(grace_days, late_fee_bps, default_after_months)
    if tenant.id == landlord.id:
        raise SamePartyError
    if Role.TENANT.value not in tenant.roles:
        raise NotATenantError
    if Role.LANDLORD.value not in landlord.roles:
        raise NotALandlordError
    if live_membership(db, tenant.id) is not None:
        raise AgreementExistsError

    agreement_id = uuid.uuid4()  # known up front so the escrow code is deterministic (R9)
    escrow = _ensure_account(
        db,
        code=escrow_account_code(agreement_id),
        name=f"Equity escrow – {property_label[:80]}",
        owner_id=tenant.id,
        actor_type=actor_type,
        actor_id=actor_id,
    )
    rent_payable = _ensure_account(
        db,
        code=rent_payable_account_code(landlord.id),
        name=f"Rent payable – {_first_name(landlord, 'landlord')}",
        owner_id=landlord.id,
        actor_type=actor_type,
        actor_id=actor_id,
    )
    agreement = RtoAgreement(
        id=agreement_id,
        tenant_user_id=tenant.id,
        landlord_user_id=landlord.id,
        property_label=property_label,
        purchase_price=purchase_price,
        monthly_rent=monthly_rent,
        start_date=start_date,
        grace_days=grace_days,
        late_fee_bps=late_fee_bps,
        default_after_months=default_after_months,
        fees_from=start_date,
        escrow_account_id=escrow.id,
        rent_payable_account_id=rent_payable.id,
        created_by_type=actor_type,
        created_by_id=actor_id,
    )
    try:
        with db.begin_nested():
            db.add(agreement)
            db.flush()
            db.add(
                RtoCoBuyer(
                    agreement_id=agreement.id,
                    user_id=tenant.id,
                    is_lead=True,
                    added_by_type=actor_type,
                    added_by_id=actor_id,
                )
            )
            db.flush()
    except IntegrityError:
        # lost a race on uq_rto_agreements_active_tenant or uq_rto_co_buyers_live_user
        raise AgreementExistsError from None

    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="rto.agreement_created",
        entity_type="rto_agreement",
        entity_id=str(agreement.id),
        details={
            "tenant_user_id": str(tenant.id),
            "landlord_user_id": str(landlord.id),
            "property_label": property_label,
            "purchase_price": purchase_price,
            "monthly_rent": monthly_rent,
            "start_date": start_date.isoformat(),
            "grace_days": grace_days,
            "late_fee_pct": rules.format_fee_pct(late_fee_bps),
            "default_after_months": default_after_months,
            "escrow_account_code": escrow.code,
            "rent_payable_account_code": rent_payable.code,
        },
    )
    db.commit()
    db.refresh(agreement)
    return agreement


# ---- derived figures -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _SplitRent:
    """One split's rent and fee portions on the rent payable account, and its timing."""

    effective_at: datetime
    rent: int
    fee: int
    reversed_at: datetime | None


def _rent_timeline(db: Session, agreement: RtoAgreement) -> list[_SplitRent]:
    rows = db.execute(
        select(
            RtoSplit.journal_entry_id,
            RtoSplit.effective_at,
            RtoSplit.fee,
            func.coalesce(func.sum(Posting.amount), 0),
        )
        .outerjoin(
            Posting,
            (Posting.entry_id == RtoSplit.journal_entry_id)
            & (Posting.account_id == agreement.rent_payable_account_id)
            & (Posting.side == Side.CREDIT.value),
        )
        .where(RtoSplit.agreement_id == agreement.id)
        .group_by(RtoSplit.journal_entry_id, RtoSplit.effective_at, RtoSplit.fee)
    ).all()
    if not rows:
        return []
    reversals = dict(
        db.execute(
            select(JournalEntry.reverses_entry_id, JournalEntry.posted_at).where(
                JournalEntry.reverses_entry_id.in_([r[0] for r in rows])
            )
        ).all()
    )
    return [
        _SplitRent(
            effective_at=effective_at,
            rent=int(credited) - fee,
            fee=fee,
            reversed_at=reversals.get(entry_id),
        )
        for entry_id, effective_at, fee, credited in rows
    ]


def _counts(s: _SplitRent, as_of: datetime | None) -> bool:
    """Whether split `s` counts at `as_of` (None = everything recorded so far)."""
    if as_of is None:
        return s.reversed_at is None
    return s.effective_at <= as_of and (s.reversed_at is None or s.reversed_at > as_of)


def _applied(timeline: list[_SplitRent], as_of: datetime | None = None) -> int:
    return sum(s.rent for s in timeline if _counts(s, as_of))


def rent_applied(db: Session, agreement: RtoAgreement, as_of: datetime | None = None) -> int:
    """Rent (excluding fees) applied by this agreement's non-reversed splits.

    With `as_of`, only splits effective at or before it, less reversals made by then (R3).
    """
    return _applied(_rent_timeline(db, agreement), as_of)


def _balance(db: Session, account: LedgerAccount | None) -> int:
    if account is None:
        return 0
    return ledger_service.balances_for(db, [account])[account.id]


def equity_of(db: Session, agreement: RtoAgreement) -> int:
    return _balance(db, ledger_service.get_account(db, agreement.escrow_account_id))


# ---- late fees -----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DueFee:
    month_index: int
    due_date: date
    grace_deadline: date
    unpaid_at_deadline: int
    amount: int


def late_fee_history(db: Session, agreement: RtoAgreement) -> list[RtoLateFee]:
    return list(
        db.scalars(
            select(RtoLateFee)
            .where(RtoLateFee.agreement_id == agreement.id)
            .order_by(RtoLateFee.month_index)
        )
    )


def _fees_paid(timeline: list[_SplitRent]) -> int:
    return sum(s.fee for s in timeline if s.reversed_at is None)


def _due_fees(
    agreement: RtoAgreement,
    now: datetime,
    timeline: list[_SplitRent],
    fee_rows: list[RtoLateFee],
) -> list[DueFee]:
    """Fees that are due by `now` but not yet charged. Pure computation (research R5)."""
    if not agreement.is_active or agreement.late_fee_bps == 0:
        return []
    charged = {f.month_index for f in fee_rows}
    out = []
    for k in rules.fee_candidates(
        agreement.start_date,
        agreement.grace_days,
        agreement.fees_from,
        rules.dar_date(now),
        charged,
    ):
        due = rules.month_due_date(agreement.start_date, k)
        deadline = rules.grace_deadline(due, agreement.grace_days)
        unpaid = rules.month_unpaid(
            k, agreement.monthly_rent, _applied(timeline, rules.deadline_cutoff(deadline))
        )
        amount = rules.late_fee(unpaid, agreement.late_fee_bps)
        if amount > 0:
            out.append(DueFee(k, due, deadline, unpaid, amount))
    return out


def due_fees(db: Session, agreement: RtoAgreement, now: datetime) -> list[DueFee]:
    return _due_fees(agreement, now, _rent_timeline(db, agreement), late_fee_history(db, agreement))


def assess_agreement(
    db: Session,
    agreement: RtoAgreement,
    now: datetime,
    *,
    trigger: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> list[RtoLateFee]:
    """Charge every fee due by `now`. Never commits; the caller holds the agreement row lock."""
    charged = []
    for due in due_fees(db, agreement, now):
        fee = RtoLateFee(
            agreement_id=agreement.id,
            month_index=due.month_index,
            due_date=due.due_date,
            grace_deadline=due.grace_deadline,
            unpaid_at_deadline=due.unpaid_at_deadline,
            bps=agreement.late_fee_bps,
            amount=due.amount,
            trigger=trigger,
            actor_type=actor_type,
            actor_id=actor_id,
        )
        try:
            with db.begin_nested():
                db.add(fee)
                db.flush()
        except IntegrityError:  # already charged by a concurrent check
            continue
        record_audit(
            db,
            actor_type=actor_type,
            actor_id=actor_id,
            action="rto.late_fee_charged",
            entity_type="rto_agreement",
            entity_id=str(agreement.id),
            details={
                "late_fee_id": str(fee.id),
                "month_index": due.month_index,
                "due_date": due.due_date.isoformat(),
                "grace_deadline": due.grace_deadline.isoformat(),
                "unpaid_at_deadline": due.unpaid_at_deadline,
                "late_fee_pct": rules.format_fee_pct(agreement.late_fee_bps),
                "amount": due.amount,
                "trigger": trigger,
            },
        )
        charged.append(fee)
    if charged:
        db.flush()
    return charged


@dataclass(frozen=True, slots=True)
class LateCheckResult:
    agreements_checked: int
    fees_charged: int
    fee_total: int


def assess_all(
    db: Session,
    *,
    trigger: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    now: datetime | None = None,
) -> LateCheckResult:
    """Charge due fees on every active agreement, one locked transaction per agreement."""
    now = now or datetime.now(UTC)
    ids = list(
        db.scalars(
            select(RtoAgreement.id)
            .where(RtoAgreement.is_active.is_(True))
            .order_by(RtoAgreement.created_at)
        )
    )
    db.commit()
    checked = count = total = 0
    for agreement_id in ids:
        agreement = _agreement_for_update(db, agreement_id)
        if agreement is None or not agreement.is_active:
            db.commit()
            continue
        fees = assess_agreement(
            db, agreement, now, trigger=trigger, actor_type=actor_type, actor_id=actor_id
        )
        db.commit()
        checked += 1
        count += len(fees)
        total += sum(f.amount for f in fees)
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="rto.late_check_run",
        entity_type="rto_late_check",
        entity_id=rules.dar_date(now).isoformat(),
        details={
            "agreements_checked": checked,
            "fees_charged": count,
            "fee_total": total,
            "trigger": trigger,
        },
    )
    db.commit()
    return LateCheckResult(checked, count, total)


# ---- figures -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class AgreementFigures:
    equity: int
    remaining: int
    ownership_pct: Decimal
    rent_applied: int
    months_due: int
    rent_owed_now: int
    unapplied_credit: int
    fees_owed: int = 0
    status: str = "current"
    late_months: int = 0
    days_late: int = 0
    next_due_date: date | None = None
    next_grace_deadline: date | None = None
    paid_to_landlord: int = 0
    overdue_amount: int = 0


def _paid_to_landlord(
    db: Session, timeline: list[_SplitRent], ending: RtoAgreementEnding | None
) -> int:
    """Rent and fees credited to the landlord: by non-reversed splits, plus the settlement.

    Distinct from rent applied, which leaves the settlement out on purpose (research R6).
    """
    paid = sum(s.rent + s.fee for s in timeline if s.reversed_at is None)
    if ending is not None and ending.journal_entry_id is not None:
        if ending.journal_entry_id not in ledger_service.reversed_by_map(
            db, [ending.journal_entry_id]
        ):
            paid += ending.to_landlord
    return paid


def agreement_figures(
    db: Session, agreement: RtoAgreement, now: datetime | None = None
) -> AgreementFigures:
    now = now or datetime.now(UTC)
    ending = agreement.ending
    if ending is not None:
        now = min(now, ending.created_at)  # an ended agreement's figures are frozen
    today = rules.dar_date(now)
    timeline = _rent_timeline(db, agreement)
    fee_rows = late_fee_history(db, agreement)
    equity = equity_of(db, agreement)
    applied = _applied(timeline)
    months = rules.months_due(agreement.start_date, today)
    common = dict(
        paid_to_landlord=_paid_to_landlord(db, timeline, ending),
        equity=equity,
        remaining=max(0, agreement.purchase_price - equity),
        ownership_pct=rules.ownership_pct(equity, agreement.purchase_price),
        rent_applied=applied,
        months_due=months,
        unapplied_credit=_balance(db, _receipts_account(db, agreement.tenant_user_id)),
    )
    if ending is not None:
        return AgreementFigures(rent_owed_now=0, status=ending.outcome, **common)

    pending = sum(d.amount for d in _due_fees(agreement, now, timeline, fee_rows))
    fees_owed = max(0, sum(f.amount for f in fee_rows) - _fees_paid(timeline) + pending)
    rent = agreement.monthly_rent
    late = rules.late_month_indices(
        agreement.start_date, rent, agreement.grace_days, applied, today
    )
    next_due, next_deadline = rules.next_due(
        agreement.start_date, rent, agreement.grace_days, applied, today
    )
    overdue = rules.overdue_rent(late, rent, applied) + fees_owed if late else 0
    return AgreementFigures(
        rent_owed_now=rules.rent_owed(months, rent, applied),
        fees_owed=fees_owed,
        overdue_amount=overdue,
        status=rules.status(len(late), agreement.default_after_months),
        late_months=len(late),
        days_late=rules.days_late(agreement.start_date, agreement.grace_days, late, today),
        next_due_date=next_due,
        next_grace_deadline=next_deadline,
        **common,
    )


# ---- splitting -----------------------------------------------------------------------------


def split_credit(
    db: Session,
    *,
    agreement: RtoAgreement,
    kind: SplitKind,
    amount: int,
    as_of: datetime,
    receipts_account_id: uuid.UUID,
    payer_user_id: uuid.UUID,
    payment_event_id: uuid.UUID | None,
    source_ref: str,
    description: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> RtoSplit | None:
    """Split `amount` (already credited to the payer's receipts): fees, rent, equity.

    Never commits. The caller must hold the agreement's row lock. Fees due by `as_of` are
    charged first, so this payment can cover them. Returns None when nothing could be applied
    (no fees or rent owed and escrow full); for payments that is audited as rto.split_skipped.
    """
    assess_agreement(
        db,
        agreement,
        as_of,
        trigger="payment" if kind == "payment" else "apply",
        actor_type=actor_type,
        actor_id=actor_id,
    )
    timeline = _rent_timeline(db, agreement)
    applied = _applied(timeline)
    fees_owed = max(
        0, sum(f.amount for f in late_fee_history(db, agreement)) - _fees_paid(timeline)
    )
    equity = equity_of(db, agreement)
    months = rules.months_due(agreement.start_date, rules.dar_date(as_of))
    parts = rules.split(
        amount,
        rules.rent_owed(months, agreement.monthly_rent, applied),
        max(0, agreement.purchase_price - equity),
        fees_owed,
    )
    if parts.fee + parts.rent + parts.equity == 0:
        if kind == "payment":
            record_audit(
                db,
                actor_type=actor_type,
                actor_id=actor_id,
                action="rto.split_skipped",
                entity_type="rto_agreement",
                entity_id=str(agreement.id),
                details={
                    "payment_event_id": str(payment_event_id) if payment_event_id else None,
                    "source_amount": amount,
                    "reason": "nothing_owed_and_escrow_full",
                },
            )
            db.flush()
        return None

    to_landlord = parts.fee + parts.rent
    lines = [Line(receipts_account_id, Side.DEBIT, to_landlord + parts.equity)]
    if to_landlord:
        lines.append(Line(agreement.rent_payable_account_id, Side.CREDIT, to_landlord))
    if parts.equity:
        lines.append(Line(agreement.escrow_account_id, Side.CREDIT, parts.equity))
    entry, created = ledger_service.post_entry(
        db,
        lines=lines,
        description=description[:200],
        source_type=SourceType.RTO_SPLIT,
        source_ref=source_ref,
        actor_type=actor_type,
        actor_id=actor_id,
        commit=False,
    )
    if not created:  # an exact replay of an already recorded split
        existing = db.scalars(
            select(RtoSplit).where(RtoSplit.journal_entry_id == entry.id)
        ).one_or_none()
        if existing is not None:
            return existing

    record = RtoSplit(
        agreement_id=agreement.id,
        kind=kind,
        payment_event_id=payment_event_id,
        source_amount=amount,
        fee=parts.fee,
        effective_at=as_of,
        journal_entry_id=entry.id,
        payer_user_id=payer_user_id,
        actor_type=actor_type,
        actor_id=actor_id,
    )
    with db.begin_nested():
        db.add(record)
        db.flush()
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="rto.split_posted",
        entity_type="rto_agreement",
        entity_id=str(agreement.id),
        details={
            "split_id": str(record.id),
            "kind": kind,
            "payer_user_id": str(payer_user_id),
            "payment_event_id": str(payment_event_id) if payment_event_id else None,
            "entry_no": entry.entry_no,
            "source_amount": amount,
            "fee": parts.fee,
            "rent": parts.rent,
            "equity": parts.equity,
            "unapplied": parts.unapplied,
        },
    )
    db.flush()
    db.refresh(record)
    return record


def split_for_event(
    db: Session,
    *,
    event_id: uuid.UUID,
    provider_txn_id: str,
    amount: int,
    tenant_id: uuid.UUID,
    receipts_account_id: uuid.UUID,
    as_of: datetime,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> RtoSplit | None:
    """Split a payment just credited to `tenant_id`, if they are a live co-buyer somewhere."""
    agreement = active_agreement_for_update(db, tenant_id)
    if agreement is None:
        return None
    return split_credit(
        db,
        agreement=agreement,
        kind="payment",
        amount=amount,
        as_of=as_of,
        receipts_account_id=receipts_account_id,
        payer_user_id=tenant_id,
        payment_event_id=event_id,
        source_ref=f"split:{event_id}",
        description=f"Rent-to-own split of {provider_txn_id}",
        actor_type=actor_type,
        actor_id=actor_id,
    )


def split_entry_nos(db: Session, event_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """{payment_event_id: entry_no of its split} for the events that were split."""
    if not event_ids:
        return {}
    rows = db.execute(
        select(RtoSplit.payment_event_id, JournalEntry.entry_no)
        .join(JournalEntry, JournalEntry.id == RtoSplit.journal_entry_id)
        .where(RtoSplit.payment_event_id.in_(event_ids))
    )
    return {event_id: entry_no for event_id, entry_no in rows}


def apply_unapplied(
    db: Session,
    *,
    agreement_id: uuid.UUID,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    user_id: uuid.UUID | None = None,
) -> RtoSplit:
    """Apply a co-buyer's whole unapplied credit (receipts balance), rent first, and commit.

    `user_id` defaults to the lead. Raises AgreementNotFoundError, AgreementInactiveError,
    NotCoBuyerError, NoUnappliedCreditError or NothingToApplyError.
    """
    agreement = _agreement_for_update(db, agreement_id)
    if agreement is None:
        raise AgreementNotFoundError
    if not agreement.is_active:
        raise AgreementInactiveError
    payer_id = agreement.tenant_user_id if user_id is None else user_id
    if live_membership(db, payer_id, agreement.id) is None:
        raise NotCoBuyerError
    receipts = _receipts_account(db, payer_id)
    credit = _balance(db, receipts)
    if receipts is None or credit <= 0:
        raise NoUnappliedCreditError
    n = 1 + (
        db.scalar(
            select(func.count())
            .select_from(RtoSplit)
            .where(RtoSplit.agreement_id == agreement.id, RtoSplit.kind == "apply")
        )
        or 0
    )
    record = split_credit(
        db,
        agreement=agreement,
        kind="apply",
        amount=credit,
        as_of=datetime.now(UTC),
        receipts_account_id=receipts.id,
        payer_user_id=payer_id,
        payment_event_id=None,
        source_ref=f"apply:{agreement.id}:{n}",
        description=f"Rent-to-own: applied unapplied credit ({agreement.property_label})",
        actor_type=actor_type,
        actor_id=actor_id,
    )
    if record is None:
        raise NothingToApplyError
    view = split_views(db, agreement, [record])[0]
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="rto.credit_applied",
        entity_type="rto_agreement",
        entity_id=str(agreement.id),
        details={
            "split_id": str(record.id),
            "payer_user_id": str(payer_id),
            "entry_no": view.entry_no,
            "source_amount": credit,
            "fee": view.fee,
            "rent": view.rent,
            "equity": view.equity,
            "unapplied": view.unapplied,
        },
    )
    db.commit()
    return record


# ---- history and queries -------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SplitView:
    split: RtoSplit
    entry_no: int
    rent: int
    equity: int
    unapplied: int
    reversed: bool
    provider_txn_id: str | None
    fee: int = 0


def split_views(db: Session, agreement: RtoAgreement, splits: list[RtoSplit]) -> list[SplitView]:
    """Per-split fee/rent/equity: rent payable credit minus the recorded fee, and escrow."""
    entry_ids = [s.journal_entry_id for s in splits]
    if not entry_ids:
        return []
    credited: dict[tuple[uuid.UUID, uuid.UUID], int] = {}
    rows = db.execute(
        select(Posting.entry_id, Posting.account_id, func.sum(Posting.amount))
        .where(
            Posting.entry_id.in_(entry_ids),
            Posting.side == Side.CREDIT.value,
            Posting.account_id.in_(
                [agreement.rent_payable_account_id, agreement.escrow_account_id]
            ),
        )
        .group_by(Posting.entry_id, Posting.account_id)
    )
    for entry_id, account_id, total in rows:
        credited[(entry_id, account_id)] = int(total)
    reversed_map = ledger_service.reversed_by_map(db, entry_ids)
    views = []
    for s in splits:
        rent = credited.get((s.journal_entry_id, agreement.rent_payable_account_id), 0) - s.fee
        equity = credited.get((s.journal_entry_id, agreement.escrow_account_id), 0)
        views.append(
            SplitView(
                split=s,
                entry_no=s.journal_entry.entry_no,
                rent=rent,
                equity=equity,
                unapplied=s.source_amount - s.fee - rent - equity,
                reversed=s.journal_entry_id in reversed_map,
                provider_txn_id=s.payment_event.provider_txn_id if s.payment_event else None,
                fee=s.fee,
            )
        )
    return views


def split_history(
    db: Session,
    agreement: RtoAgreement,
    limit: int = HISTORY_LIMIT,
    payer_user_id: uuid.UUID | None = None,
) -> list[SplitView]:
    """Newest first; only `payer_user_id`'s splits when given (a co-buyer's own view, R7)."""
    query = select(RtoSplit).where(RtoSplit.agreement_id == agreement.id)
    if payer_user_id is not None:
        query = query.where(RtoSplit.payer_user_id == payer_user_id)
    splits = list(
        db.scalars(
            query.order_by(
                RtoSplit.effective_at.desc(), RtoSplit.created_at.desc(), RtoSplit.id.desc()
            ).limit(limit)
        )
    )
    return split_views(db, agreement, splits)


def my_agreement(db: Session, user: User) -> RtoAgreement | None:
    return active_agreement(db, user.id)


def is_member(agreement: RtoAgreement, user_id: uuid.UUID) -> bool:
    """Whether `user_id` has any membership of the agreement, live or left."""
    return any(m.user_id == user_id for m in agreement.co_buyers)


def visible_agreement(db: Session, agreement_id: uuid.UUID, user: User) -> RtoAgreement | None:
    """The agreement for an admin, its landlord or any co-buyer (even one who left); else None."""
    agreement = get_agreement(db, agreement_id)
    if agreement is None:
        return None
    if (
        Role.PLATFORM_ADMIN.value in user.roles
        or user.id == agreement.landlord_user_id
        or is_member(agreement, user.id)
    ):
        return agreement
    return None


def landlord_agreements(db: Session, landlord: User) -> list[RtoAgreement]:
    return list(
        db.scalars(
            select(RtoAgreement)
            .where(RtoAgreement.landlord_user_id == landlord.id)
            .order_by(RtoAgreement.is_active.desc(), RtoAgreement.created_at.desc())
        )
    )


def list_agreements(
    db: Session,
    *,
    limit: int,
    offset: int,
    status: str | None = None,
    now: datetime | None = None,
) -> tuple[list[RtoAgreement], int]:
    """Newest first. A status filter is applied in memory, since status is computed (R8)."""
    query = select(RtoAgreement).order_by(RtoAgreement.created_at.desc(), RtoAgreement.id.desc())
    if status is None:
        total = db.scalar(select(func.count()).select_from(RtoAgreement)) or 0
        return list(db.scalars(query.limit(limit).offset(offset))), total
    now = now or datetime.now(UTC)
    matching = [a for a in db.scalars(query) if agreement_figures(db, a, now).status == status]
    return matching[offset : offset + limit], len(matching)


def last_agreement(db: Session, user: User) -> RtoAgreement | None:
    """The caller's most recent agreement through any membership, active or ended."""
    return db.scalars(
        select(RtoAgreement)
        .join(RtoCoBuyer, RtoCoBuyer.agreement_id == RtoAgreement.id)
        .where(RtoCoBuyer.user_id == user.id)
        .order_by(
            RtoAgreement.is_active.desc(),
            RtoCoBuyer.left_at.is_(None).desc(),
            RtoCoBuyer.joined_at.desc(),
        )
        .limit(1)
    ).first()


def unapplied_credit_of(db: Session, user_id: uuid.UUID) -> int:
    """A person's unapplied credit: the balance of their receipts account."""
    return _balance(db, _receipts_account(db, user_id))


# ---- co-buyers and the cap table (phase 006) -----------------------------------------------


def contributions(db: Session, agreement: RtoAgreement) -> dict[uuid.UUID, int]:
    """{payer: escrow credited by their non-reversed splits} in one grouped query (R2, R3)."""
    reversal = select(JournalEntry.id).where(
        JournalEntry.reverses_entry_id == RtoSplit.journal_entry_id
    )
    rows = db.execute(
        select(RtoSplit.payer_user_id, func.sum(Posting.amount))
        .join(
            Posting,
            (Posting.entry_id == RtoSplit.journal_entry_id)
            & (Posting.account_id == agreement.escrow_account_id)
            & (Posting.side == Side.CREDIT.value),
        )
        .where(RtoSplit.agreement_id == agreement.id, ~exists(reversal))
        .group_by(RtoSplit.payer_user_id)
    )
    return {payer: int(total) for payer, total in rows}


@dataclass(frozen=True, slots=True)
class CapRow:
    member: RtoCoBuyer
    contributed: int
    equity_share_pct: Decimal
    property_pct: Decimal


@dataclass(frozen=True, slots=True)
class CapTable:
    rows: list[CapRow]
    unattributed: int
    total_contributed: int  # = the escrow (at ending, for ended agreements)
    total_property_pct: Decimal
    shares_sum_below_100: bool

    def contributed_by(self, user_id: uuid.UUID) -> int:
        return sum(r.contributed for r in self.rows if r.member.user_id == user_id)


def cap_table(db: Session, agreement: RtoAgreement) -> CapTable:
    """One row per membership, by joined_at. Computed from the ledger, never stored (R3).

    A removed membership shows 0; a person's contribution goes on their latest non-removed
    row. Escrow not covered by any split (a manual adjusting entry) is `unattributed`. An ended
    agreement's table is frozen at the ending: the settlement only debits escrow.
    """
    by_payer = contributions(db, agreement)
    members = list(agreement.co_buyers)
    holder: dict[uuid.UUID, RtoCoBuyer] = {}
    for m in members:  # ordered by joined_at, so the latest non-removed row wins
        if m.left_reason != "removed":
            holder[m.user_id] = m
    amounts = [by_payer.get(m.user_id, 0) if holder.get(m.user_id) is m else 0 for m in members]
    attributed = sum(amounts)
    ending = agreement.ending
    escrow = ending.escrow_balance if ending is not None else equity_of(db, agreement)
    rows = [
        CapRow(
            member=m,
            contributed=amount,
            equity_share_pct=rules.share_pct(amount, attributed),
            property_pct=rules.ownership_pct(amount, agreement.purchase_price),
        )
        for m, amount in zip(members, amounts, strict=True)
    ]
    shares = sum((r.equity_share_pct for r in rows), Decimal("0.00"))
    return CapTable(
        rows=rows,
        unattributed=escrow - attributed,
        total_contributed=escrow,
        total_property_pct=rules.ownership_pct(escrow, agreement.purchase_price),
        shares_sum_below_100=attributed > 0 and shares < Decimal("100.00"),
    )


def add_co_buyer(
    db: Session,
    *,
    agreement_id: uuid.UUID,
    user: User,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> RtoAgreement:
    """Add `user` as a co-buyer of an active agreement, under its row lock, and commit (R8, R9).

    Raises AgreementNotFoundError, AgreementInactiveError, SamePartyError (the landlord),
    NotATenantError, AlreadyCoBuyerError or CoBuyerLimitError.
    """
    agreement = _agreement_for_update(db, agreement_id)
    if agreement is None:
        raise AgreementNotFoundError
    if not agreement.is_active:
        raise AgreementInactiveError
    if user.id == agreement.landlord_user_id:
        raise SamePartyError
    if Role.TENANT.value not in user.roles:
        raise NotATenantError
    if live_membership(db, user.id) is not None:
        raise AlreadyCoBuyerError
    count = live_co_buyer_count(db, agreement.id)
    if count >= rules.MAX_CO_BUYERS:
        raise CoBuyerLimitError
    try:
        with db.begin_nested():
            db.add(
                RtoCoBuyer(
                    agreement_id=agreement.id,
                    user_id=user.id,
                    is_lead=False,
                    added_by_type=actor_type,
                    added_by_id=actor_id,
                )
            )
            db.flush()
    except IntegrityError:  # lost a race on uq_rto_co_buyers_live_user
        raise AlreadyCoBuyerError from None
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="rto.co_buyer_added",
        entity_type="rto_agreement",
        entity_id=str(agreement.id),
        details={
            "agreement_id": str(agreement.id),
            "user_id": str(user.id),
            "is_lead": False,
            "co_buyer_count": count + 1,
        },
    )
    db.commit()
    db.expire(agreement, ["co_buyers"])
    return agreement


def remove_co_buyer(
    db: Session,
    *,
    agreement_id: uuid.UUID,
    user_id: uuid.UUID,
    reason: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> RtoAgreement:
    """Remove a live, non-lead co-buyer who has contributed nothing, and commit (R8).

    Raises InvalidTerms (reason), AgreementNotFoundError, AgreementInactiveError,
    NotCoBuyerError, LeadRemovalError or ContributedError.
    """
    reason = rules.validate_reason(reason)
    agreement = _agreement_for_update(db, agreement_id)
    if agreement is None:
        raise AgreementNotFoundError
    if not agreement.is_active:
        raise AgreementInactiveError
    member = live_membership(db, user_id, agreement.id)
    if member is None:
        raise NotCoBuyerError
    if member.is_lead:
        raise LeadRemovalError
    db.expire(agreement, ["co_buyers"])
    if cap_table(db, agreement).contributed_by(user_id) > 0:
        raise ContributedError
    member.left_at = datetime.now(UTC)
    member.left_reason = "removed"
    member.removed_by_type = actor_type
    member.removed_by_id = actor_id
    member.remove_reason = reason
    db.flush()
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="rto.co_buyer_removed",
        entity_type="rto_agreement",
        entity_id=str(agreement.id),
        details={
            "agreement_id": str(agreement.id),
            "user_id": str(user_id),
            "reason": reason,
            "co_buyer_count": live_co_buyer_count(db, agreement.id),
        },
    )
    db.commit()
    db.expire(agreement, ["co_buyers"])
    return agreement


# ---- ending an agreement in default --------------------------------------------------------


def end_agreement(
    db: Session,
    *,
    agreement_id: uuid.UUID,
    outcome: str,
    reason: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    now: datetime | None = None,
) -> RtoAgreementEnding:
    """Convert or forfeit an agreement in default, settling its escrow, and commit (R6).

    Arrears and fees go to the landlord's rent payable up to the escrow balance; the rest
    goes back to the co-buyers' receipts as unapplied credit, in proportion to their
    contributions (largest remainder, 006 R5), in the same entry. Every live membership ends.
    Raises InvalidTerms, AgreementNotFoundError, AgreementEndedError or NotInDefaultError.
    """
    from app.services.payments import ensure_receipts_account  # avoid an import cycle

    if outcome not in rules.OUTCOMES:
        raise rules.InvalidTerms("Outcome must be converted or forfeited")
    reason = rules.validate_reason(reason)
    agreement = _agreement_for_update(db, agreement_id)
    if agreement is None:
        raise AgreementNotFoundError
    if agreement.ending is not None or not agreement.is_active:
        raise AgreementEndedError
    now = now or datetime.now(UTC)
    assess_agreement(db, agreement, now, trigger="ending", actor_type=actor_type, actor_id=actor_id)
    figures = agreement_figures(db, agreement, now)
    if figures.status != "in_default":
        raise NotInDefaultError

    escrow = figures.equity
    owed = figures.rent_owed_now + figures.fees_owed
    to_landlord = min(escrow, owed)
    to_tenant = escrow - to_landlord

    db.expire(agreement, ["co_buyers"])
    live = [r for r in cap_table(db, agreement).rows if r.member.left_at is None]
    shares = rules.largest_remainder(
        to_tenant,
        [r.contributed for r in live],
        [0 if r.member.is_lead else i + 1 for i, r in enumerate(live)],
    )
    returns = [(r.member.user, amount) for r, amount in zip(live, shares, strict=True) if amount]

    entry = None
    if escrow > 0:
        lines = [Line(agreement.escrow_account_id, Side.DEBIT, escrow)]
        if to_landlord:
            lines.append(Line(agreement.rent_payable_account_id, Side.CREDIT, to_landlord))
        for user, amount in returns:
            receipts = ensure_receipts_account(db, user, actor_type=actor_type, actor_id=actor_id)
            lines.append(Line(receipts.id, Side.CREDIT, amount))
        entry, _ = ledger_service.post_entry(
            db,
            lines=lines,
            description=f"Rent-to-own {outcome}: settlement ({agreement.property_label})"[:200],
            source_type=SourceType.RTO_SETTLEMENT,
            source_ref=f"end:{agreement.id}",
            actor_type=actor_type,
            actor_id=actor_id,
            commit=False,
        )
    ending = RtoAgreementEnding(
        agreement_id=agreement.id,
        outcome=outcome,
        reason=reason,
        escrow_balance=escrow,
        rent_owed=figures.rent_owed_now,
        fees_owed=figures.fees_owed,
        to_landlord=to_landlord,
        to_tenant=to_tenant,
        shortfall=owed - to_landlord,
        journal_entry_id=entry.id if entry else None,
        actor_type=actor_type,
        actor_id=actor_id,
    )
    db.add(ending)
    agreement.is_active = False
    db.flush()
    for user, amount in returns:
        db.add(RtoEndingReturn(ending_id=ending.id, user_id=user.id, amount=amount))
    for r in live:
        r.member.left_at = ending.created_at
        r.member.left_reason = "ended"
    db.flush()
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="rto.agreement_ended",
        entity_type="rto_agreement",
        entity_id=str(agreement.id),
        details={
            "outcome": outcome,
            "reason": reason,
            "escrow_balance": escrow,
            "rent_owed": figures.rent_owed_now,
            "fees_owed": figures.fees_owed,
            "to_landlord": to_landlord,
            "to_tenant": to_tenant,
            "shortfall": owed - to_landlord,
            "entry_no": entry.entry_no if entry else None,
            "returns": [{"user_id": str(u.id), "amount": a} for u, a in returns],
        },
    )
    db.commit()
    db.expire(agreement, ["co_buyers"])
    db.refresh(agreement)
    db.refresh(ending)
    return ending
