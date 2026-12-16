"""Payments intake: control numbers, provider notifications, suspense allocation.

All money moves through `services.ledger.post_entry` (the single ledger write path), so the
DB-level balance and immutability guarantees from 0002 apply. Idempotency is layered:
- ledger: (source_type, source_ref) is unique, source_ref = "<provider>:<txn_id>"
- events: (provider, provider_txn_id) is unique
- allocations: payment_event_id is unique, ledger source_ref = "alloc:<event_id>"

A credit to a tenant with an active rent-to-own agreement is split (services.rto) inside the
same transaction as the receipt or allocation, so it is never durable but unsplit (phase 004).
A credit to a Chama member's number (phase 007) is attributed to them with a chama_deposits row
instead, in the same transaction.

Phone numbers never reach logs, audit details or ledger descriptions (constitution VII).
"""

import hashlib
import secrets
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.payments import MockMobileMoneyProvider, PaymentProvider
from app.domain import chama as chama_rules
from app.domain.ledger import AccountType, Line, Side, SourceType
from app.domain.payments import (
    InboundPayment,
    InvalidPayment,
    Outcome,
    PaymentStatus,
    generate_control_number,
    is_valid_control_number,
    normalize_control_number,
)
from app.domain.roles import Role
from app.models.chama import Chama
from app.models.ledger import LedgerAccount
from app.models.payments import ControlNumber, PaymentEvent, SuspenseAllocation
from app.models.user import User
from app.services import chama as chama_service
from app.services import ledger as ledger_service
from app.services import rto as rto_service
from app.services.audit import ActorType, record_audit

CLEARING_CODE = "1100"
SUSPENSE_CODE = "2900"
RECEIPTS_PREFIX = "2100-"
_ISSUE_ATTEMPTS = 5


class NotATenantError(Exception):
    pass


class InvalidSignatureError(Exception):
    pass


class MalformedNotificationError(Exception):
    pass


class PaymentNotFoundError(Exception):
    pass


class NotInSuspenseError(Exception):
    pass


class AlreadyAllocatedError(Exception):
    pass


class SimulatorDisabledError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class IngestOutcome:
    event: PaymentEvent
    duplicate: bool
    mismatch: bool

    @property
    def outcome(self) -> Outcome:
        return Outcome(self.event.outcome)

    @property
    def entry_no(self) -> int | None:
        return self.event.journal_entry.entry_no if self.event.journal_entry else None


# ---- helpers -------------------------------------------------------------------------------


def _is_tenant(user: User) -> bool:
    return Role.TENANT.value in user.roles


def _system_account(db: Session, code: str) -> LedgerAccount:
    account = ledger_service.get_account_by_code(db, code)
    if account is None:  # seeded by migrations 0002/0003
        raise RuntimeError(f"system ledger account {code} is missing")
    return account


def receipts_account_code(user_id: uuid.UUID) -> str:
    return f"{RECEIPTS_PREFIX}{user_id.hex[:12]}"


def ensure_receipts_account(
    db: Session, tenant: User, *, actor_type: ActorType, actor_id: uuid.UUID | None
) -> LedgerAccount:
    """The tenant's receipts liability account, created on first use."""
    code = receipts_account_code(tenant.id)
    account = ledger_service.get_account_by_code(db, code)
    if account is not None:
        return account
    first_name = (tenant.full_name.split() or ["tenant"])[0][:60]
    try:
        return ledger_service.create_account(
            db,
            code=code,
            name=f"Tenant receipts – {first_name}",
            type_=AccountType.LIABILITY,
            owner_user_id=tenant.id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
    except ledger_service.DuplicateAccountCodeError:  # created concurrently
        account = ledger_service.get_account_by_code(db, code)
        if account is None:
            raise
        return account


# ---- control numbers -----------------------------------------------------------------------


def active_control_number(db: Session, tenant_id: uuid.UUID) -> ControlNumber | None:
    return db.scalars(
        select(ControlNumber).where(
            ControlNumber.tenant_user_id == tenant_id,
            ControlNumber.is_active.is_(True),
            ControlNumber.chama_id.is_(None),  # Chama numbers (phase 007) are separate
        )
    ).one_or_none()


def find_control_number(db: Session, number: str) -> ControlNumber | None:
    return db.scalars(select(ControlNumber).where(ControlNumber.number == number)).one_or_none()


def issue_control_number(
    db: Session, *, tenant: User, actor_type: ActorType, actor_id: uuid.UUID | None
) -> tuple[ControlNumber, bool]:
    """Return (control number, created). Issuing again returns the active number."""
    if not _is_tenant(tenant):
        raise NotATenantError
    existing = active_control_number(db, tenant.id)
    if existing is not None:
        return existing, False

    account = ensure_receipts_account(db, tenant, actor_type=actor_type, actor_id=actor_id)
    for _ in range(_ISSUE_ATTEMPTS):
        control = ControlNumber(
            number=generate_control_number(),
            tenant_user_id=tenant.id,
            receipts_account_id=account.id,
        )
        try:
            with db.begin_nested():
                db.add(control)
                db.flush()
        except IntegrityError:
            # Either a number collision (retry) or a concurrent issue for this tenant.
            existing = active_control_number(db, tenant.id)
            if existing is not None:
                return existing, False
            continue
        record_audit(
            db,
            actor_type=actor_type,
            actor_id=actor_id,
            action="payments.control_number_issued",
            entity_type="control_number",
            entity_id=str(control.id),
            details={
                "number": control.number,
                "tenant_user_id": str(tenant.id),
                "receipts_account_code": account.code,
            },
        )
        db.commit()
        db.refresh(control)
        return control, True
    raise RuntimeError("could not allocate a unique control number")


def issue_chama_control_number(
    db: Session, *, member: User, chama: Chama, actor_type: ActorType, actor_id: uuid.UUID | None
) -> ControlNumber:
    """Issue a member's control number for one Chama, crediting its pool (phase 007, R2).

    Runs in the caller's transaction (the caller holds the Chama lock and commits). Returns the
    active number if one exists.
    """
    existing = _active_chama_number(db, member.id, chama.id)
    if existing is not None:
        return existing
    for _ in range(_ISSUE_ATTEMPTS):
        control = ControlNumber(
            number=generate_control_number(),
            tenant_user_id=member.id,
            receipts_account_id=chama.pool_account_id,
            chama_id=chama.id,
        )
        try:
            with db.begin_nested():
                db.add(control)
                db.flush()
        except IntegrityError:
            existing = _active_chama_number(db, member.id, chama.id)
            if existing is not None:
                return existing
            continue  # a number collision: retry
        record_audit(
            db,
            actor_type=actor_type,
            actor_id=actor_id,
            action="payments.control_number_issued",
            entity_type="control_number",
            entity_id=str(control.id),
            details={
                "number": control.number,
                "tenant_user_id": str(member.id),
                "chama_id": str(chama.id),
                "receipts_account_code": chama.pool_account.code,
            },
        )
        return control
    raise RuntimeError("could not allocate a unique control number")


def _active_chama_number(
    db: Session, member_id: uuid.UUID, chama_id: uuid.UUID
) -> ControlNumber | None:
    return db.scalars(
        select(ControlNumber).where(
            ControlNumber.tenant_user_id == member_id,
            ControlNumber.chama_id == chama_id,
            ControlNumber.is_active.is_(True),
        )
    ).one_or_none()


def deactivate_chama_control_number(
    db: Session, *, member_id: uuid.UUID, chama_id: uuid.UUID
) -> ControlNumber | None:
    """Deactivate a removed member's Chama number, in the caller's transaction. Later
    payments to it go to suspense (it no longer matches)."""
    control = _active_chama_number(db, member_id, chama_id)
    if control is not None:
        control.is_active = False
        db.flush()
    return control


# ---- intake --------------------------------------------------------------------------------


def _event_by_txn(db: Session, provider: str, txn_id: str) -> PaymentEvent | None:
    return db.scalars(
        select(PaymentEvent).where(
            PaymentEvent.provider == provider, PaymentEvent.provider_txn_id == txn_id
        )
    ).one_or_none()


def _mismatched_fields(
    existing: PaymentEvent, amount: int | None, reference: str | None
) -> list[str]:
    fields = []
    if existing.amount != amount:
        fields.append("amount")
    if normalize_control_number(existing.control_number_raw) != normalize_control_number(reference):
        fields.append("reference")
    return fields


def _duplicate(
    db: Session, existing: PaymentEvent, amount: int | None, reference: str | None
) -> IngestOutcome:
    fields = _mismatched_fields(existing, amount, reference)
    if fields:
        record_audit(
            db,
            actor_type="system",
            actor_id=None,
            action="payments.duplicate_mismatch",
            entity_type="payment_event",
            entity_id=str(existing.id),
            details={
                "provider": existing.provider,
                "provider_txn_id": existing.provider_txn_id,
                "fields": fields,
            },
        )
        db.commit()
    return IngestOutcome(event=existing, duplicate=True, mismatch=bool(fields))


def _match(db: Session, reference: str) -> ControlNumber | None:
    number = normalize_control_number(reference)
    if not is_valid_control_number(number):
        return None
    control = find_control_number(db, number)
    return control if control is not None and control.is_active else None


def _post_receipt(db: Session, payment: InboundPayment, control: ControlNumber | None):
    clearing = _system_account(db, CLEARING_CODE)
    if control is not None:
        credit_id = control.receipts_account_id
        description = f"Mobile money receipt {payment.provider_txn_id}"
    else:
        credit_id = _system_account(db, SUSPENSE_CODE).id
        description = f"Unallocated mobile money receipt {payment.provider_txn_id}"
    entry, _ = ledger_service.post_entry(
        db,
        lines=[
            Line(clearing.id, Side.DEBIT, payment.amount),
            Line(credit_id, Side.CREDIT, payment.amount),
        ],
        description=description,
        source_type=SourceType.MOBILE_MONEY_RECEIPT,
        source_ref=f"{payment.provider}:{payment.provider_txn_id}",
        actor_type="system",
        actor_id=None,
        commit=False,  # committed with the payment event (and RTO split) in ingest()
    )
    return entry


def ingest(
    db: Session,
    provider: PaymentProvider,
    raw_body: bytes,
    headers: Mapping[str, str],
    *,
    received_at: datetime | None = None,
) -> IngestOutcome:
    """Verify, dedupe, match and post one provider notification.

    `received_at` back-dates the event; only the development simulator passes it (phase 005).

    Raises InvalidSignatureError (nothing stored) or MalformedNotificationError (nothing
    stored). Everything else is recorded as a payment event.
    """
    digest = hashlib.sha256(raw_body).hexdigest()
    if not provider.verify(raw_body, headers):
        record_audit(
            db,
            actor_type="system",
            actor_id=None,
            action="payments.signature_rejected",
            entity_type="payment_webhook",
            entity_id=digest[:16],
            details={"provider": provider.name, "payload_sha256": digest},
        )
        db.commit()
        raise InvalidSignatureError

    payment: InboundPayment | None = None
    invalid: InvalidPayment | None = None
    try:
        payment = provider.parse(raw_body)
    except InvalidPayment as exc:
        if exc.provider_txn_id is None:
            raise MalformedNotificationError from None
        invalid = exc

    if payment is not None:
        txn_id, amount, reference = (
            payment.provider_txn_id,
            payment.amount,
            payment.control_number_raw,
        )
    elif invalid is not None and invalid.provider_txn_id is not None:
        txn_id = invalid.provider_txn_id
        amount = invalid.fields.get("amount")
        reference = invalid.fields.get("control_number_raw")
    else:  # pragma: no cover - parse() either returns or raises InvalidPayment
        raise MalformedNotificationError

    existing = _event_by_txn(db, provider.name, txn_id)
    if existing is not None:
        return _duplicate(db, existing, amount, reference)

    control: ControlNumber | None = None
    if payment is not None:
        control = _match(db, payment.control_number_raw)
        try:
            entry = _post_receipt(db, payment, control)
        except ledger_service.IdempotencyConflictError:
            # A concurrent twin with different content posted first.
            twin = _event_by_txn(db, provider.name, txn_id)
            if twin is None:
                raise
            return _duplicate(db, twin, amount, reference)
        event = PaymentEvent(
            provider=provider.name,
            provider_txn_id=txn_id,
            control_number_raw=payment.control_number_raw,
            amount=payment.amount,
            currency=payment.currency,
            payer_masked=payment.payer_masked,
            provider_paid_at=payment.paid_at,
            outcome=(Outcome.MATCHED if control else Outcome.SUSPENSE).value,
            control_number_id=control.id if control else None,
            journal_entry_id=entry.id,
            payload_sha256=digest,
        )
        if received_at is not None:
            event.received_at = received_at
    elif invalid is not None:
        event = PaymentEvent(
            provider=provider.name,
            provider_txn_id=txn_id,
            control_number_raw=invalid.fields.get("control_number_raw"),
            amount=invalid.fields.get("amount"),
            currency=invalid.fields.get("currency"),
            payer_masked=invalid.fields.get("payer_masked") or "unknown",
            provider_paid_at=invalid.fields.get("paid_at"),
            outcome=Outcome.REJECTED.value,
            reject_reason=invalid.reason[:200],
            payload_sha256=digest,
        )
    else:  # pragma: no cover
        raise MalformedNotificationError

    try:
        with db.begin_nested():
            db.add(event)
            db.flush()
    except IntegrityError:
        twin = _event_by_txn(db, provider.name, txn_id)
        if twin is None:
            raise
        return _duplicate(db, twin, amount, reference)

    db.refresh(event)
    if payment is not None and control is not None and control.chama_id is not None:
        chama_service.record_deposit(
            db, event=event, chama_id=control.chama_id, member_user_id=control.tenant_user_id
        )
    elif payment is not None and control is not None:
        rto_service.split_for_event(
            db,
            event_id=event.id,
            provider_txn_id=txn_id,
            amount=payment.amount,
            tenant_id=control.tenant_user_id,
            receipts_account_id=control.receipts_account_id,
            as_of=event.received_at,
            actor_type="system",
            actor_id=None,
        )
    record_audit(
        db,
        actor_type="system",
        actor_id=None,
        action="payments.received",
        entity_type="payment_event",
        entity_id=str(event.id),
        details={
            "provider": event.provider,
            "provider_txn_id": txn_id,
            "outcome": event.outcome,
            "amount": event.amount,
            "entry_no": event.journal_entry.entry_no if event.journal_entry else None,
            "reject_reason": event.reject_reason,
        },
    )
    db.commit()
    return IngestOutcome(event=event, duplicate=False, mismatch=False)


def simulate(
    db: Session,
    provider: MockMobileMoneyProvider,
    *,
    enabled: bool,
    control_number: str,
    amount: int,
    txn_id: str | None = None,
    received_at: datetime | None = None,
) -> IngestOutcome:
    """Build a correctly signed mock notification and send it down the real intake path.

    `received_at` (development only) back-dates the receipt, so lateness can be demonstrated.
    It must be timezone-aware and not in the future.
    """
    if not enabled:
        raise SimulatorDisabledError
    if received_at is not None and (received_at.tzinfo is None or received_at > datetime.now(UTC)):
        raise ValueError("received_at must be timezone-aware and not in the future")
    raw, headers = provider.build(
        {
            "transaction_id": txn_id or f"SIM-{secrets.token_hex(6).upper()}",
            "reference": control_number,
            "amount": amount,
            "currency": "TZS",
        }
    )
    return ingest(db, provider, raw, headers, received_at=received_at)


# ---- suspense allocation -------------------------------------------------------------------


def _allocation_for(db: Session, event_id: uuid.UUID) -> SuspenseAllocation | None:
    return db.scalars(
        select(SuspenseAllocation).where(SuspenseAllocation.payment_event_id == event_id)
    ).one_or_none()


def allocate_suspense(
    db: Session,
    *,
    event_id: uuid.UUID,
    tenant: User,
    note: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> PaymentEvent:
    event = db.get(PaymentEvent, event_id)
    if event is None:
        raise PaymentNotFoundError
    if event.outcome != Outcome.SUSPENSE.value:
        raise NotInSuspenseError
    if _allocation_for(db, event.id) is not None:
        raise AlreadyAllocatedError
    if not _is_tenant(tenant):
        raise NotATenantError
    if event.amount is None:  # impossible for suspense (ck_payment_events_money)
        raise NotInSuspenseError

    note = note.strip()
    account = ensure_receipts_account(db, tenant, actor_type=actor_type, actor_id=actor_id)
    suspense = _system_account(db, SUSPENSE_CODE)
    try:
        entry, _ = ledger_service.post_entry(
            db,
            lines=[
                Line(suspense.id, Side.DEBIT, event.amount),
                Line(account.id, Side.CREDIT, event.amount),
            ],
            description=f"Allocation of {event.provider_txn_id}: {note}"[:200],
            source_type=SourceType.SUSPENSE_ALLOCATION,
            source_ref=f"alloc:{event.id}",
            actor_type=actor_type,
            actor_id=actor_id,
            commit=False,  # committed with the allocation row (and RTO split) below
        )
    except ledger_service.IdempotencyConflictError:
        raise AlreadyAllocatedError from None  # a concurrent allocation won

    # A replayed entry (created=False) still needs its allocation row if a previous attempt
    # stopped between the two writes; the unique constraints reject a second allocation.
    allocation = SuspenseAllocation(
        payment_event_id=event.id,
        tenant_user_id=tenant.id,
        note=note,
        journal_entry_id=entry.id,
        actor_type=actor_type,
        actor_id=actor_id,
    )
    try:
        with db.begin_nested():
            db.add(allocation)
            db.flush()
    except IntegrityError:
        raise AlreadyAllocatedError from None

    rto_service.split_for_event(
        db,
        event_id=event.id,
        provider_txn_id=event.provider_txn_id,
        amount=event.amount,
        tenant_id=tenant.id,
        receipts_account_id=account.id,
        as_of=datetime.now(UTC),
        actor_type=actor_type,
        actor_id=actor_id,
    )
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="payments.suspense_allocated",
        entity_type="payment_event",
        entity_id=str(event.id),
        details={
            "tenant_user_id": str(tenant.id),
            "entry_no": entry.entry_no,
            "amount": event.amount,
        },
    )
    db.commit()
    db.refresh(event)
    return event


def allocate_suspense_to_chama(
    db: Session,
    *,
    event_id: uuid.UUID,
    chama_id: uuid.UUID,
    member_id: uuid.UUID,
    note: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> PaymentEvent:
    """Credit a suspense payment to a Chama member's contribution (phase 007, R3).

    Posts Dr 2900 / Cr pool with the same `alloc:<event>` key as a tenant allocation, so an
    event is allocated at most once either way. Raises PaymentNotFoundError,
    NotInSuspenseError, AlreadyAllocatedError, chama.ChamaNotFound, chama.NotMember or
    ChamaRuleError (note).
    """
    event = db.get(PaymentEvent, event_id)
    if event is None:
        raise PaymentNotFoundError
    if event.outcome != Outcome.SUSPENSE.value or event.amount is None:
        raise NotInSuspenseError
    if _allocation_for(db, event.id) is not None:
        raise AlreadyAllocatedError
    chama = chama_service.get_chama(db, chama_id)
    if chama is None:
        raise chama_service.ChamaNotFound
    if chama_service.live_member(db, chama.id, member_id) is None:
        raise chama_service.NotMember
    note = chama_rules.validate_text(note, "Note", 3, 200)

    suspense = _system_account(db, SUSPENSE_CODE)
    try:
        entry, _ = ledger_service.post_entry(
            db,
            lines=[
                Line(suspense.id, Side.DEBIT, event.amount),
                Line(chama.pool_account_id, Side.CREDIT, event.amount),
            ],
            description=f"Allocation of {event.provider_txn_id} to {chama.name}: {note}"[:200],
            source_type=SourceType.SUSPENSE_ALLOCATION,
            source_ref=f"alloc:{event.id}",
            actor_type=actor_type,
            actor_id=actor_id,
            commit=False,
        )
    except ledger_service.IdempotencyConflictError:
        raise AlreadyAllocatedError from None
    allocation = SuspenseAllocation(
        payment_event_id=event.id,
        tenant_user_id=member_id,
        chama_id=chama.id,
        note=note,
        journal_entry_id=entry.id,
        actor_type=actor_type,
        actor_id=actor_id,
    )
    try:
        with db.begin_nested():
            db.add(allocation)
            db.flush()
    except IntegrityError:
        raise AlreadyAllocatedError from None
    chama_service.record_deposit(
        db,
        event=event,
        chama_id=chama.id,
        member_user_id=member_id,
        via="allocation",
        entry=entry,
        actor_type=actor_type,
        actor_id=actor_id,
    )
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="payments.suspense_allocated",
        entity_type="payment_event",
        entity_id=str(event.id),
        details={
            "tenant_user_id": str(member_id),
            "chama_id": str(chama.id),
            "entry_no": entry.entry_no,
            "amount": event.amount,
        },
    )
    db.commit()
    db.refresh(event)
    return event


# ---- queries -------------------------------------------------------------------------------


def event_status(event: PaymentEvent) -> PaymentStatus:
    if event.allocation is not None:
        return PaymentStatus.ALLOCATED
    return PaymentStatus(event.outcome)


def _status_filter(status: PaymentStatus):
    allocated = (
        select(SuspenseAllocation.id)
        .where(SuspenseAllocation.payment_event_id == PaymentEvent.id)
        .exists()
    )
    if status is PaymentStatus.ALLOCATED:
        return allocated
    if status is PaymentStatus.SUSPENSE:
        return (PaymentEvent.outcome == Outcome.SUSPENSE.value) & ~allocated
    return PaymentEvent.outcome == status.value


def _page(db: Session, condition, *, limit: int, offset: int) -> tuple[list[PaymentEvent], int]:
    count = select(func.count()).select_from(PaymentEvent)
    items = select(PaymentEvent).order_by(PaymentEvent.received_at.desc(), PaymentEvent.id.desc())
    if condition is not None:
        count = count.where(condition)
        items = items.where(condition)
    total = db.scalar(count) or 0
    return list(db.scalars(items.limit(limit).offset(offset)).unique()), total


def list_events(
    db: Session, *, status: PaymentStatus | None, limit: int, offset: int
) -> tuple[list[PaymentEvent], int]:
    return _page(db, _status_filter(status) if status else None, limit=limit, offset=offset)


def my_receipts(
    db: Session, user: User, *, limit: int, offset: int
) -> tuple[list[PaymentEvent], int]:
    """Events credited to `user`: matched to one of their control numbers or allocated to them."""
    mine_matched = PaymentEvent.control_number_id.in_(
        select(ControlNumber.id).where(ControlNumber.tenant_user_id == user.id)
    )
    mine_allocated = PaymentEvent.id.in_(
        select(SuspenseAllocation.payment_event_id).where(
            SuspenseAllocation.tenant_user_id == user.id
        )
    )
    return _page(db, or_(mine_matched, mine_allocated), limit=limit, offset=offset)


def credited_tenant_id(event: PaymentEvent) -> uuid.UUID | None:
    if event.allocation is not None:
        return event.allocation.tenant_user_id
    if event.control_number is not None:
        return event.control_number.tenant_user_id
    return None
