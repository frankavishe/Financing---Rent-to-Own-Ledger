"""Rent-to-own: agreements, the rent-first split of credited payments, and derived figures.

Money moves only through `services.ledger.post_entry` (source_type rto_split). Splits never
commit on their own: they run inside the caller's transaction (payment intake, suspense
allocation or apply-credit), so a credited payment is never left durable but unsplit
(research R1). Splits for one agreement are serialized by a row lock on the agreement (R2).

Rent and equity amounts are not stored; they are read back from ledger postings (R3).
Phone numbers never reach audit details, logs or ledger descriptions (constitution VII).
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain import rto as rules
from app.domain.ledger import AccountType, Line, Side, SourceType
from app.domain.roles import Role
from app.models.ledger import JournalEntry, LedgerAccount, Posting
from app.models.rto import RtoAgreement, RtoSplit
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


def active_agreement(db: Session, tenant_id: uuid.UUID) -> RtoAgreement | None:
    return db.scalars(
        select(RtoAgreement).where(
            RtoAgreement.tenant_user_id == tenant_id, RtoAgreement.is_active.is_(True)
        )
    ).one_or_none()


def active_agreement_for_update(db: Session, tenant_id: uuid.UUID) -> RtoAgreement | None:
    """The tenant's active agreement, row-locked until the transaction ends (research R2)."""
    return db.scalars(
        select(RtoAgreement)
        .where(RtoAgreement.tenant_user_id == tenant_id, RtoAgreement.is_active.is_(True))
        .with_for_update(of=RtoAgreement)
        .execution_options(populate_existing=True)
    ).one_or_none()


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
) -> RtoAgreement:
    """Create an agreement with immutable terms plus its escrow and rent payable accounts.

    Raises InvalidTerms, SamePartyError, NotATenantError, NotALandlordError or
    AgreementExistsError.
    """
    property_label = property_label.strip()
    rules.validate_terms(purchase_price, monthly_rent, property_label)
    if tenant.id == landlord.id:
        raise SamePartyError
    if Role.TENANT.value not in tenant.roles:
        raise NotATenantError
    if Role.LANDLORD.value not in landlord.roles:
        raise NotALandlordError
    if active_agreement(db, tenant.id) is not None:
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
        escrow_account_id=escrow.id,
        rent_payable_account_id=rent_payable.id,
        created_by_type=actor_type,
        created_by_id=actor_id,
    )
    try:
        with db.begin_nested():
            db.add(agreement)
            db.flush()
    except IntegrityError:
        raise AgreementExistsError from None  # lost a race on uq_rto_agreements_active_tenant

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
            "escrow_account_code": escrow.code,
            "rent_payable_account_code": rent_payable.code,
        },
    )
    db.commit()
    db.refresh(agreement)
    return agreement


# ---- derived figures -----------------------------------------------------------------------


def _split_entry_ids(agreement_id: uuid.UUID):
    return select(RtoSplit.journal_entry_id).where(RtoSplit.agreement_id == agreement_id)


def rent_applied(db: Session, agreement: RtoAgreement) -> int:
    """Net rent (C − D) on rent payable across this agreement's splits and their reversals."""
    split_ids = _split_entry_ids(agreement.id)
    signed = case((Posting.side == Side.CREDIT.value, Posting.amount), else_=-Posting.amount)
    total = db.scalar(
        select(func.coalesce(func.sum(signed), 0))
        .join(JournalEntry, JournalEntry.id == Posting.entry_id)
        .where(
            Posting.account_id == agreement.rent_payable_account_id,
            or_(JournalEntry.id.in_(split_ids), JournalEntry.reverses_entry_id.in_(split_ids)),
        )
    )
    return int(total or 0)


def _balance(db: Session, account: LedgerAccount | None) -> int:
    if account is None:
        return 0
    return ledger_service.balances_for(db, [account])[account.id]


def equity_of(db: Session, agreement: RtoAgreement) -> int:
    return _balance(db, ledger_service.get_account(db, agreement.escrow_account_id))


@dataclass(frozen=True, slots=True)
class AgreementFigures:
    equity: int
    remaining: int
    ownership_pct: Decimal
    rent_applied: int
    months_due: int
    rent_owed_now: int
    unapplied_credit: int


def agreement_figures(
    db: Session, agreement: RtoAgreement, now: datetime | None = None
) -> AgreementFigures:
    now = now or datetime.now(UTC)
    equity = equity_of(db, agreement)
    applied = rent_applied(db, agreement)
    months = rules.months_due(agreement.start_date, rules.dar_date(now))
    return AgreementFigures(
        equity=equity,
        remaining=max(0, agreement.purchase_price - equity),
        ownership_pct=rules.ownership_pct(equity, agreement.purchase_price),
        rent_applied=applied,
        months_due=months,
        rent_owed_now=rules.rent_owed(months, agreement.monthly_rent, applied),
        unapplied_credit=_balance(db, _receipts_account(db, agreement.tenant_user_id)),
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
    payment_event_id: uuid.UUID | None,
    source_ref: str,
    description: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> RtoSplit | None:
    """Split `amount` (already credited to the tenant's receipts) rent-first. Never commits.

    The caller must hold the agreement's row lock. Returns None when nothing could be applied
    (no rent owed and escrow full); for payments that is audited as rto.split_skipped.
    """
    applied = rent_applied(db, agreement)
    equity = equity_of(db, agreement)
    months = rules.months_due(agreement.start_date, rules.dar_date(as_of))
    parts = rules.split(
        amount,
        rules.rent_owed(months, agreement.monthly_rent, applied),
        max(0, agreement.purchase_price - equity),
    )
    if parts.rent + parts.equity == 0:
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

    lines = [Line(receipts_account_id, Side.DEBIT, parts.rent + parts.equity)]
    if parts.rent:
        lines.append(Line(agreement.rent_payable_account_id, Side.CREDIT, parts.rent))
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
        journal_entry_id=entry.id,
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
            "payment_event_id": str(payment_event_id) if payment_event_id else None,
            "entry_no": entry.entry_no,
            "source_amount": amount,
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
    """Split a payment just credited to `tenant_id`, if they have an active agreement."""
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
    db: Session, *, agreement_id: uuid.UUID, actor_type: ActorType, actor_id: uuid.UUID | None
) -> RtoSplit:
    """Apply the tenant's whole unapplied credit (receipts balance), rent first, and commit.

    Raises AgreementNotFoundError, AgreementInactiveError, NoUnappliedCreditError or
    NothingToApplyError.
    """
    agreement = _agreement_for_update(db, agreement_id)
    if agreement is None:
        raise AgreementNotFoundError
    if not agreement.is_active:
        raise AgreementInactiveError
    receipts = _receipts_account(db, agreement.tenant_user_id)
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
            "entry_no": view.entry_no,
            "source_amount": credit,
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


def split_views(db: Session, agreement: RtoAgreement, splits: list[RtoSplit]) -> list[SplitView]:
    """Per-split rent/equity read from each split entry's postings."""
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
        rent = credited.get((s.journal_entry_id, agreement.rent_payable_account_id), 0)
        equity = credited.get((s.journal_entry_id, agreement.escrow_account_id), 0)
        views.append(
            SplitView(
                split=s,
                entry_no=s.journal_entry.entry_no,
                rent=rent,
                equity=equity,
                unapplied=s.source_amount - rent - equity,
                reversed=s.journal_entry_id in reversed_map,
                provider_txn_id=s.payment_event.provider_txn_id if s.payment_event else None,
            )
        )
    return views


def split_history(
    db: Session, agreement: RtoAgreement, limit: int = HISTORY_LIMIT
) -> list[SplitView]:
    splits = list(
        db.scalars(
            select(RtoSplit)
            .where(RtoSplit.agreement_id == agreement.id)
            .order_by(RtoSplit.created_at.desc(), RtoSplit.id.desc())
            .limit(limit)
        )
    )
    return split_views(db, agreement, splits)


def my_agreement(db: Session, user: User) -> RtoAgreement | None:
    return active_agreement(db, user.id)


def visible_agreement(db: Session, agreement_id: uuid.UUID, user: User) -> RtoAgreement | None:
    """The agreement if `user` is an admin or one of its parties; None otherwise (404, not 403)."""
    agreement = get_agreement(db, agreement_id)
    if agreement is None:
        return None
    if Role.PLATFORM_ADMIN.value in user.roles or user.id in (
        agreement.tenant_user_id,
        agreement.landlord_user_id,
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


def list_agreements(db: Session, *, limit: int, offset: int) -> tuple[list[RtoAgreement], int]:
    total = db.scalar(select(func.count()).select_from(RtoAgreement)) or 0
    items = db.scalars(
        select(RtoAgreement)
        .order_by(RtoAgreement.created_at.desc(), RtoAgreement.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(items), total
