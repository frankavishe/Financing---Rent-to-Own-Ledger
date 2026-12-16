"""Chama multi-signature escrow (phase 007).

Each Chama has one liability pool account (`2500-<hex>`). Members pay in with their own
Chama control number through the 003 intake, which calls `record_deposit` (Dr 1100 / Cr pool).
Money leaves the pool only to a verified payee (`2400-<hex>` payable), in one entry
(`disb:<request id>`), once a quorum of admins other than the requester has approved with a
one-time code (research R1, R7, R9).

Every state change first locks the Chama row (`_lock_chama`), so concurrent approvals and
concurrent requests are serialized (R6). Deposits do not lock: they only raise the available
amount. Overdue pending requests are shown as expired on read and persisted as expired by the
next write on that Chama, or by `expire_requests` (R8). Every public write takes an optional
`now` so tests can move the clock instead of back-dating guarded rows.

Phone numbers, payout destinations and codes never reach audit details, logs or ledger
descriptions (constitution VII).
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.sms import SmsSender
from app.core.config import get_settings
from app.domain import chama as rules
from app.domain.chama import ChamaRuleError, CloseReason, Outcome, RequestStatus
from app.domain.ledger import AccountType, Line, Side, SourceType
from app.domain.roles import Role
from app.models.chama import (
    Chama,
    ChamaAdmin,
    ChamaDecision,
    ChamaDeposit,
    ChamaMember,
    ChamaOtp,
    DisbursementRequest,
    Payee,
)
from app.models.ledger import JournalEntry, LedgerAccount
from app.models.payments import ControlNumber, PaymentEvent
from app.models.user import User
from app.services import ledger as ledger_service
from app.services.audit import ActorType, record_audit

# ---- errors (mapped to HTTP in api/chama.py and to messages in cli.py) ---------------------


class ChamaNotFound(Exception):
    pass


class DuplicateChamaName(Exception):
    pass


class DuplicateAdmin(Exception):
    """The same person appears twice in a new Chama's admin list."""


class RoleMissing(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotChamaAdmin(Exception):
    pass


class AlreadyAdmin(Exception):
    pass


class AdminRemovalBlocked(Exception):
    pass


class AlreadyMember(Exception):
    pass


class NotMember(Exception):
    pass


class PayeeNotFound(Exception):
    pass


class PayeeNotVerified(Exception):
    pass


class PayeeRevoked(Exception):
    pass


class RequestNotFound(Exception):
    pass


class RequestNotPending(Exception):
    pass


class RequesterCannotDecide(Exception):
    pass


class NotRequester(Exception):
    pass


class AlreadyDecided(Exception):
    pass


class InsufficientAvailable(Exception):
    def __init__(self, available: int) -> None:
        super().__init__(available)
        self.available = available


class PayeeNoLongerVerified(Exception):
    """Raised at execution; the request has been cancelled (payee_revoked) and committed."""


class InvalidCode(Exception):
    def __init__(self, attempts_left: int) -> None:
        super().__init__(attempts_left)
        self.attempts_left = attempts_left


class CodeLocked(Exception):
    pass


ADMIN_ROLE_MESSAGE = "Chama admin must have the chama_admin role"
MEMBER_ROLE_MESSAGE = "Member must have the chama_member or chama_admin role"


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(UTC)


# ---- reads ---------------------------------------------------------------------------------


def get_chama(db: Session, chama_id: uuid.UUID) -> Chama | None:
    return db.get(Chama, chama_id)


def _lock_chama(db: Session, chama_id: uuid.UUID) -> Chama:
    """Row-lock the Chama for the rest of the transaction (R6); same pattern as services/rto."""
    chama = db.scalars(
        select(Chama)
        .where(Chama.id == chama_id)
        .with_for_update(of=Chama)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if chama is None:
        raise ChamaNotFound
    return chama


def live_admin(db: Session, chama_id: uuid.UUID, user_id: uuid.UUID) -> ChamaAdmin | None:
    return db.scalars(
        select(ChamaAdmin).where(
            ChamaAdmin.chama_id == chama_id,
            ChamaAdmin.user_id == user_id,
            ChamaAdmin.removed_at.is_(None),
        )
    ).one_or_none()


def live_member(db: Session, chama_id: uuid.UUID, user_id: uuid.UUID) -> ChamaMember | None:
    return db.scalars(
        select(ChamaMember).where(
            ChamaMember.chama_id == chama_id,
            ChamaMember.user_id == user_id,
            ChamaMember.removed_at.is_(None),
        )
    ).one_or_none()


def live_admin_ids(db: Session, chama_id: uuid.UUID) -> set[uuid.UUID]:
    return set(
        db.scalars(
            select(ChamaAdmin.user_id).where(
                ChamaAdmin.chama_id == chama_id, ChamaAdmin.removed_at.is_(None)
            )
        )
    )


def live_member_count(db: Session, chama_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count()).where(
                ChamaMember.chama_id == chama_id, ChamaMember.removed_at.is_(None)
            )
        )
        or 0
    )


def pool_balance(db: Session, chama: Chama) -> int:
    account = db.get(LedgerAccount, chama.pool_account_id)
    assert account is not None  # noqa: S101 - FK NOT NULL
    return ledger_service.balances_for(db, [account])[account.id]


def _pending_requests(db: Session, chama_id: uuid.UUID) -> list[DisbursementRequest]:
    return list(
        db.scalars(
            select(DisbursementRequest).where(
                DisbursementRequest.chama_id == chama_id,
                DisbursementRequest.status == RequestStatus.PENDING.value,
            )
        )
    )


def reserved(db: Session, chama: Chama, now: datetime | None = None) -> int:
    now = _now(now)
    return sum(r.amount for r in _pending_requests(db, chama.id) if now < r.expires_at)


def available(db: Session, chama: Chama, now: datetime | None = None) -> int:
    now = _now(now)
    pending = [(r.amount, r.expires_at) for r in _pending_requests(db, chama.id)]
    return rules.available_balance(pool_balance(db, chama), pending, now)


def total_disbursed(db: Session, chama_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(DisbursementRequest.amount), 0)).where(
                DisbursementRequest.chama_id == chama_id,
                DisbursementRequest.status == RequestStatus.EXECUTED.value,
            )
        )
        or 0
    )


def effective_status(request: DisbursementRequest, now: datetime | None = None) -> RequestStatus:
    return rules.effective_status(request.status, request.expires_at, _now(now))


# ---- closing requests (always under the Chama lock) ----------------------------------------


def _close(
    db: Session,
    request: DisbursementRequest,
    *,
    status: RequestStatus,
    reason: CloseReason,
    closed_at: datetime,
    journal_entry_id: uuid.UUID | None = None,
) -> None:
    request.status = status.value
    request.close_reason = reason.value
    request.closed_at = closed_at
    request.journal_entry_id = journal_entry_id
    db.flush()


def _cancel(
    db: Session,
    request: DisbursementRequest,
    reason: CloseReason,
    now: datetime,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> None:
    _close(db, request, status=RequestStatus.CANCELLED, reason=reason, closed_at=now)
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="chama.request_cancelled",
        entity_type="chama_request",
        entity_id=str(request.id),
        details={
            "chama_id": str(request.chama_id),
            "request_id": str(request.id),
            "amount": request.amount,
            "reason": reason.value,
        },
    )


def _persist_expired(db: Session, chama: Chama, now: datetime) -> int:
    """Store `expired` for overdue pending requests of a locked Chama (R8)."""
    count = 0
    for request in _pending_requests(db, chama.id):
        if now >= request.expires_at:
            _close(
                db,
                request,
                status=RequestStatus.EXPIRED,
                reason=CloseReason.EXPIRED,
                closed_at=request.expires_at,
            )
            record_audit(
                db,
                actor_type="system",
                actor_id=None,
                action="chama.request_expired",
                entity_type="chama_request",
                entity_id=str(request.id),
                details={
                    "chama_id": str(chama.id),
                    "request_id": str(request.id),
                    "amount": request.amount,
                },
            )
            count += 1
    return count


def _tally(
    db: Session, request: DisbursementRequest, admin_ids: set[uuid.UUID]
) -> tuple[int, int, int]:
    """(eligible, approvals, rejections), counting only live admins other than the requester."""
    eligible_ids = admin_ids - {request.requested_by_id}
    rows = db.execute(
        select(ChamaDecision.admin_user_id, ChamaDecision.decision).where(
            ChamaDecision.request_id == request.id
        )
    ).all()
    approvals = sum(1 for uid, d in rows if d == "approve" and uid in eligible_ids)
    rejections = sum(1 for uid, d in rows if d == "reject" and uid in eligible_ids)
    return len(eligible_ids), approvals, rejections


def _execute(
    db: Session,
    chama: Chama,
    request: DisbursementRequest,
    now: datetime,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    approvals: int,
) -> None:
    """Post the single payout entry (Dr pool / Cr payee payable) and mark it executed.

    Raises PayeeNoLongerVerified after cancelling the request (the caller commits), or
    InsufficientAvailable if the pool no longer covers the amount (the caller rolls back).
    """
    payee = db.get(Payee, request.payee_id, populate_existing=True)
    assert payee is not None  # noqa: S101 - FK NOT NULL
    if payee.status != "verified" or payee.payable_account_id is None:
        _cancel(db, request, CloseReason.PAYEE_REVOKED, now, "system", None)
        raise PayeeNoLongerVerified
    balance = pool_balance(db, chama)
    if balance < request.amount:
        raise InsufficientAvailable(balance)
    entry, _ = ledger_service.post_entry(
        db,
        lines=[
            Line(chama.pool_account_id, Side.DEBIT, request.amount),
            Line(payee.payable_account_id, Side.CREDIT, request.amount),
        ],
        description=f"Chama disbursement to {payee.name}: {request.purpose}"[:200],
        source_type=SourceType.CHAMA_DISBURSEMENT,
        source_ref=f"disb:{request.id}",
        actor_type=actor_type,
        actor_id=actor_id,
        commit=False,
    )
    _close(
        db,
        request,
        status=RequestStatus.EXECUTED,
        reason=CloseReason.QUORUM_REACHED,
        closed_at=now,
        journal_entry_id=entry.id,
    )
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="chama.request_executed",
        entity_type="chama_request",
        entity_id=str(request.id),
        details={
            "chama_id": str(chama.id),
            "request_id": str(request.id),
            "payee_id": str(payee.id),
            "amount": request.amount,
            "entry_no": entry.entry_no,
            "approvals": approvals,
            "quorum": chama.quorum,
        },
    )


def _reevaluate_pending(
    db: Session,
    chama: Chama,
    now: datetime,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> int:
    """After an admin or quorum change: cancel requests that can no longer pass (or whose
    requester was removed) and execute those that now meet the quorum. Returns how many
    requests were closed."""
    admin_ids = live_admin_ids(db, chama.id)
    closed = 0
    for request in _pending_requests(db, chama.id):
        if request.requested_by_id not in admin_ids:
            _cancel(db, request, CloseReason.ADMIN_REMOVED, now, actor_type, actor_id)
            closed += 1
            continue
        eligible, approvals, rejections = _tally(db, request, admin_ids)
        outcome = rules.request_outcome(chama.quorum, eligible, approvals, rejections)
        if outcome is Outcome.REJECT:
            _cancel(db, request, CloseReason.ADMIN_REMOVED, now, actor_type, actor_id)
            closed += 1
        elif outcome is Outcome.EXECUTE:
            try:
                with db.begin_nested():
                    _execute(db, chama, request, now, actor_type, actor_id, approvals)
                closed += 1
            except PayeeNoLongerVerified:
                # The savepoint rolled back _execute's own cancellation; record it here.
                _cancel(db, request, CloseReason.PAYEE_REVOKED, now, actor_type, actor_id)
                closed += 1
            except InsufficientAvailable:
                pass  # stays pending; a later approval or change re-checks it
    return closed


# ---- setup ---------------------------------------------------------------------------------


def _has_role(user: User, *roles: Role) -> bool:
    return any(r.value in user.roles for r in roles)


def _name_taken(db: Session, name: str) -> bool:
    return (db.scalar(select(func.count()).where(func.lower(Chama.name) == name.lower())) or 0) > 0


def create_chama(
    db: Session,
    *,
    name: str,
    admins: list[User],
    quorum: int,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> Chama:
    """Create a Chama with its pool account and admin rows, and commit (FR-001, FR-004).

    Raises ChamaRuleError (name, quorum), DuplicateAdmin, RoleMissing or DuplicateChamaName.
    """
    name = rules.validate_text(name, "Name", 3, 120)
    if len({a.id for a in admins}) != len(admins):
        raise DuplicateAdmin
    for admin in admins:
        if not _has_role(admin, Role.CHAMA_ADMIN):
            raise RoleMissing(ADMIN_ROLE_MESSAGE)
    rules.validate_quorum(quorum, len(admins))
    if _name_taken(db, name):
        raise DuplicateChamaName

    chama_id = uuid.uuid4()
    account = ledger_service.create_account(  # commits; a zero-balance account on a lost race
        db,
        code=rules.pool_account_code(chama_id),
        name=f"Chama escrow – {name}"[:120],
        type_=AccountType.LIABILITY,
        owner_user_id=None,
        actor_type=actor_type,
        actor_id=actor_id,
    )
    chama = Chama(
        id=chama_id,
        name=name,
        quorum=quorum,
        pool_account_id=account.id,
        created_by_type=actor_type,
        created_by_id=actor_id,
    )
    try:
        with db.begin_nested():
            db.add(chama)
            db.flush()
    except IntegrityError:
        raise DuplicateChamaName from None
    for admin in admins:
        db.add(
            ChamaAdmin(
                chama_id=chama.id,
                user_id=admin.id,
                added_by_type=actor_type,
                added_by_id=actor_id,
            )
        )
    db.flush()
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="chama.created",
        entity_type="chama",
        entity_id=str(chama.id),
        details={
            "chama_id": str(chama.id),
            "pool_account_code": account.code,
            "quorum": quorum,
            "admin_count": len(admins),
            "admin_user_ids": [str(a.id) for a in admins],
        },
    )
    db.commit()
    db.refresh(chama)
    return chama


def add_admin(
    db: Session,
    *,
    chama_id: uuid.UUID,
    user: User,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> Chama:
    chama = _lock_chama(db, chama_id)
    if not _has_role(user, Role.CHAMA_ADMIN):
        raise RoleMissing(ADMIN_ROLE_MESSAGE)
    if live_admin(db, chama.id, user.id) is not None:
        raise AlreadyAdmin
    try:
        with db.begin_nested():
            db.add(
                ChamaAdmin(
                    chama_id=chama.id,
                    user_id=user.id,
                    added_by_type=actor_type,
                    added_by_id=actor_id,
                )
            )
            db.flush()
    except IntegrityError:
        raise AlreadyAdmin from None
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="chama.admin_added",
        entity_type="chama",
        entity_id=str(chama.id),
        details={
            "chama_id": str(chama.id),
            "user_id": str(user.id),
            "admin_count": len(live_admin_ids(db, chama.id)),
        },
    )
    db.commit()
    return _fresh(db, chama)


def remove_admin(
    db: Session,
    *,
    chama_id: uuid.UUID,
    user_id: uuid.UUID,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    now: datetime | None = None,
) -> Chama:
    """Remove a live admin while at least quorum + 1 admins remain (R5), then cancel the
    pending requests that can no longer pass (R9)."""
    now = _now(now)
    chama = _lock_chama(db, chama_id)
    admin = live_admin(db, chama.id, user_id)
    if admin is None:
        raise NotChamaAdmin
    count = len(live_admin_ids(db, chama.id))
    if count - 1 < chama.quorum + 1:
        raise AdminRemovalBlocked
    _persist_expired(db, chama, now)
    admin.removed_at = now
    admin.removed_by_type = actor_type
    admin.removed_by_id = actor_id
    db.flush()
    cancelled = _reevaluate_pending(db, chama, now, actor_type, actor_id)
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="chama.admin_removed",
        entity_type="chama",
        entity_id=str(chama.id),
        details={
            "chama_id": str(chama.id),
            "user_id": str(user_id),
            "admin_count": count - 1,
            "requests_closed": cancelled,
        },
    )
    db.commit()
    return _fresh(db, chama)


def set_quorum(
    db: Session,
    *,
    chama_id: uuid.UUID,
    quorum: int,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    now: datetime | None = None,
) -> Chama:
    now = _now(now)
    chama = _lock_chama(db, chama_id)
    rules.validate_quorum(quorum, len(live_admin_ids(db, chama.id)))
    old = chama.quorum
    _persist_expired(db, chama, now)
    chama.quorum = quorum
    db.flush()
    closed = _reevaluate_pending(db, chama, now, actor_type, actor_id)
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="chama.quorum_changed",
        entity_type="chama",
        entity_id=str(chama.id),
        details={"chama_id": str(chama.id), "from": old, "to": quorum, "requests_closed": closed},
    )
    db.commit()
    return _fresh(db, chama)


def add_member(
    db: Session,
    *,
    chama_id: uuid.UUID,
    user: User,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> tuple[Chama, ControlNumber]:
    """Add a member and issue their Chama control number, in one transaction (FR-003, FR-005)."""
    from app.services import payments as payments_service  # avoid an import cycle

    chama = _lock_chama(db, chama_id)
    if not _has_role(user, Role.CHAMA_MEMBER, Role.CHAMA_ADMIN):
        raise RoleMissing(MEMBER_ROLE_MESSAGE)
    if live_member(db, chama.id, user.id) is not None:
        raise AlreadyMember
    try:
        with db.begin_nested():
            db.add(
                ChamaMember(
                    chama_id=chama.id,
                    user_id=user.id,
                    added_by_type=actor_type,
                    added_by_id=actor_id,
                )
            )
            db.flush()
    except IntegrityError:
        raise AlreadyMember from None
    control = payments_service.issue_chama_control_number(
        db, member=user, chama=chama, actor_type=actor_type, actor_id=actor_id
    )
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="chama.member_added",
        entity_type="chama",
        entity_id=str(chama.id),
        details={
            "chama_id": str(chama.id),
            "user_id": str(user.id),
            "control_number_id": str(control.id),
            "member_count": live_member_count(db, chama.id),
        },
    )
    db.commit()
    return _fresh(db, chama), control


def remove_member(
    db: Session,
    *,
    chama_id: uuid.UUID,
    user_id: uuid.UUID,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> Chama:
    """Remove a member and deactivate their Chama number. Their deposits stay attributed."""
    from app.services import payments as payments_service  # avoid an import cycle

    chama = _lock_chama(db, chama_id)
    member = live_member(db, chama.id, user_id)
    if member is None:
        raise NotMember
    member.removed_at = datetime.now(UTC)
    member.removed_by_type = actor_type
    member.removed_by_id = actor_id
    db.flush()
    payments_service.deactivate_chama_control_number(db, member_id=user_id, chama_id=chama.id)
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="chama.member_removed",
        entity_type="chama",
        entity_id=str(chama.id),
        details={
            "chama_id": str(chama.id),
            "user_id": str(user_id),
            "member_count": live_member_count(db, chama.id),
        },
    )
    db.commit()
    return _fresh(db, chama)


def _fresh(db: Session, chama: Chama) -> Chama:
    db.expire(chama)
    db.refresh(chama)
    return chama


# ---- deposits ------------------------------------------------------------------------------


def record_deposit(
    db: Session,
    *,
    event: PaymentEvent,
    chama_id: uuid.UUID,
    member_user_id: uuid.UUID,
    via: str = "receipt",
    entry: JournalEntry | None = None,
    actor_type: ActorType = "system",
    actor_id: uuid.UUID | None = None,
) -> ChamaDeposit:
    """Attribute a pool credit to the member, in the caller's transaction (no Chama lock: a
    deposit only raises the available amount). The caller commits."""
    assert event.amount is not None  # noqa: S101 - matched/suspense events have an amount
    credit_entry = entry if entry is not None else event.journal_entry
    assert credit_entry is not None  # noqa: S101 - matched/allocated events have an entry
    deposit = ChamaDeposit(
        chama_id=chama_id,
        member_user_id=member_user_id,
        payment_event_id=event.id,
        journal_entry_id=credit_entry.id,
        amount=event.amount,
        via=via,
    )
    db.add(deposit)
    db.flush()
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="chama.deposit_recorded" if via == "receipt" else "chama.deposit_allocated",
        entity_type="chama",
        entity_id=str(chama_id),
        details={
            "chama_id": str(chama_id),
            "member_user_id": str(member_user_id),
            "payment_event_id": str(event.id),
            "amount": event.amount,
            "entry_no": credit_entry.entry_no,
            "via": via,
        },
    )
    return deposit


# ---- payees --------------------------------------------------------------------------------


def get_payee(db: Session, payee_id: uuid.UUID) -> Payee | None:
    return db.get(Payee, payee_id)


def list_payees(db: Session, status: str | None = None) -> list[Payee]:
    stmt = select(Payee).order_by(Payee.created_at.desc())
    if status == "verified":
        stmt = stmt.where(Payee.verified_at.is_not(None), Payee.revoked_at.is_(None))
    elif status == "unverified":
        stmt = stmt.where(Payee.verified_at.is_(None))
    elif status == "revoked":
        stmt = stmt.where(Payee.revoked_at.is_not(None))
    return list(db.scalars(stmt))


def add_payee(
    db: Session,
    *,
    name: str,
    kind: str,
    destination_kind: str,
    destination: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> Payee:
    name = rules.validate_text(name, "Name", 3, 120)
    if kind not in rules.PAYEE_KINDS:
        raise ChamaRuleError("Kind must be land_seller or surveyor")
    normalized = rules.validate_destination(destination_kind, destination)
    payee = Payee(
        name=name,
        kind=kind,
        destination_kind=destination_kind,
        destination=normalized,
        destination_masked=rules.mask_destination(normalized),
        created_by_type=actor_type,
        created_by_id=actor_id,
    )
    db.add(payee)
    db.flush()
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="payees.added",
        entity_type="payee",
        entity_id=str(payee.id),
        details={"payee_id": str(payee.id), "kind": kind, "destination_kind": destination_kind},
    )
    db.commit()
    db.refresh(payee)
    return payee


def _lock_payee(db: Session, payee_id: uuid.UUID) -> Payee:
    payee = db.scalars(
        select(Payee)
        .where(Payee.id == payee_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if payee is None:
        raise PayeeNotFound
    return payee


def verify_payee(
    db: Session, *, payee_id: uuid.UUID, actor_type: ActorType, actor_id: uuid.UUID | None
) -> Payee:
    """Verify a payee and create its `2400-` payable account on the first verification.

    Verifying an already verified payee changes nothing. Raises PayeeNotFound or PayeeRevoked.
    """
    payee = get_payee(db, payee_id)
    if payee is None:
        raise PayeeNotFound
    if payee.revoked_at is not None:
        raise PayeeRevoked
    if payee.verified_at is not None:
        return payee
    code = rules.payable_account_code(payee.id)
    account = ledger_service.get_account_by_code(db, code)
    if account is None:
        try:
            account = ledger_service.create_account(  # commits
                db,
                code=code,
                name=f"Payable to payee – {payee.name}"[:120],
                type_=AccountType.LIABILITY,
                owner_user_id=None,
                actor_type=actor_type,
                actor_id=actor_id,
            )
        except ledger_service.DuplicateAccountCodeError:  # verified concurrently
            account = ledger_service.get_account_by_code(db, code)
            if account is None:
                raise
    payee = _lock_payee(db, payee_id)
    if payee.revoked_at is not None:
        raise PayeeRevoked
    if payee.verified_at is not None:
        db.commit()
        return payee
    payee.verified_at = datetime.now(UTC)
    payee.verified_by_type = actor_type
    payee.verified_by_id = actor_id
    payee.payable_account_id = account.id
    db.flush()
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="payees.verified",
        entity_type="payee",
        entity_id=str(payee.id),
        details={"payee_id": str(payee.id), "payable_account_code": account.code},
    )
    db.commit()
    db.refresh(payee)
    return payee


def revoke_payee(
    db: Session,
    *,
    payee_id: uuid.UUID,
    reason: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    now: datetime | None = None,
) -> tuple[Payee, int]:
    """Revoke a verified payee and cancel its pending requests in every Chama (FR-018).

    Returns (payee, cancelled request count). Raises ChamaRuleError (reason), PayeeNotFound or
    PayeeNotVerified (unverified or already revoked).
    """
    now = _now(now)
    reason = rules.validate_text(reason, "Reason", 3, 500)
    payee = _lock_payee(db, payee_id)
    if payee.status != "verified":
        raise PayeeNotVerified
    payee.revoked_at = now
    payee.revoked_by_type = actor_type
    payee.revoked_by_id = actor_id
    payee.revoke_reason = reason
    db.flush()
    chama_ids = sorted(
        set(
            db.scalars(
                select(DisbursementRequest.chama_id).where(
                    DisbursementRequest.payee_id == payee.id,
                    DisbursementRequest.status == RequestStatus.PENDING.value,
                )
            )
        )
    )
    cancelled = 0
    for chama_id in chama_ids:
        chama = _lock_chama(db, chama_id)
        _persist_expired(db, chama, now)
        for request in _pending_requests(db, chama.id):
            if request.payee_id == payee.id:
                _cancel(db, request, CloseReason.PAYEE_REVOKED, now, actor_type, actor_id)
                cancelled += 1
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="payees.revoked",
        entity_type="payee",
        entity_id=str(payee.id),
        details={"payee_id": str(payee.id), "reason": reason, "requests_cancelled": cancelled},
    )
    db.commit()
    db.refresh(payee)
    return payee, cancelled


# ---- disbursement requests -----------------------------------------------------------------


def get_request(
    db: Session, chama_id: uuid.UUID, request_id: uuid.UUID
) -> DisbursementRequest | None:
    request = db.get(DisbursementRequest, request_id)
    if request is None or request.chama_id != chama_id:
        return None
    return request


def _locked_request(
    db: Session, chama_id: uuid.UUID, request_id: uuid.UUID
) -> tuple[Chama, DisbursementRequest]:
    chama = _lock_chama(db, chama_id)
    request = db.scalars(
        select(DisbursementRequest)
        .where(DisbursementRequest.id == request_id, DisbursementRequest.chama_id == chama.id)
        .execution_options(populate_existing=True)
    ).one_or_none()
    if request is None:
        raise RequestNotFound
    return chama, request


def create_request(
    db: Session,
    *,
    chama_id: uuid.UUID,
    admin: User,
    payee_id: uuid.UUID,
    amount: int,
    purpose: str,
    now: datetime | None = None,
) -> DisbursementRequest:
    """Reserve `amount` for a verified payee, under the Chama lock (FR-011, FR-012).

    Raises ChamaRuleError, ChamaNotFound, NotChamaAdmin, PayeeNotFound, PayeeNotVerified or
    InsufficientAvailable.
    """
    now = _now(now)
    purpose = rules.validate_text(purpose, "Purpose", 3, 500)
    if type(amount) is not int or amount <= 0:
        raise ChamaRuleError("Amount must be a positive whole number of shillings")
    chama = _lock_chama(db, chama_id)
    if live_admin(db, chama.id, admin.id) is None:
        raise NotChamaAdmin
    _persist_expired(db, chama, now)
    payee = get_payee(db, payee_id)
    if payee is None:
        raise PayeeNotFound
    if payee.status != "verified":
        db.commit()  # keep any expiry just persisted
        raise PayeeNotVerified
    free = available(db, chama, now)
    if amount > free:
        db.commit()
        raise InsufficientAvailable(free)
    request = DisbursementRequest(
        chama_id=chama.id,
        payee_id=payee.id,
        amount=amount,
        purpose=purpose,
        requested_by_id=admin.id,
        created_at=now,
        expires_at=now + rules.REQUEST_TTL,
        status=RequestStatus.PENDING.value,
    )
    db.add(request)
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=admin.id,
        action="chama.request_created",
        entity_type="chama_request",
        entity_id=str(request.id),
        details={
            "chama_id": str(chama.id),
            "request_id": str(request.id),
            "payee_id": str(payee.id),
            "amount": amount,
            "available_before": free,
        },
    )
    db.commit()
    db.refresh(request)
    return request


def _check_can_decide(
    db: Session, chama: Chama, request: DisbursementRequest, admin: User, now: datetime
) -> None:
    if live_admin(db, chama.id, admin.id) is None:
        raise NotChamaAdmin
    if request.requested_by_id == admin.id:
        raise RequesterCannotDecide
    if effective_status(request, now) is not RequestStatus.PENDING:
        raise RequestNotPending
    decided = db.scalar(
        select(func.count()).where(
            ChamaDecision.request_id == request.id, ChamaDecision.admin_user_id == admin.id
        )
    )
    if decided:
        raise AlreadyDecided


def _live_code(db: Session, request_id: uuid.UUID, admin_id: uuid.UUID) -> ChamaOtp | None:
    return db.scalars(
        select(ChamaOtp)
        .where(
            ChamaOtp.request_id == request_id,
            ChamaOtp.admin_user_id == admin_id,
            ChamaOtp.used_at.is_(None),
            ChamaOtp.superseded_at.is_(None),
        )
        .execution_options(populate_existing=True)
    ).one_or_none()


@dataclass(frozen=True, slots=True)
class OtpSent:
    sent_to: str
    expires_at: datetime


def issue_otp(
    db: Session,
    *,
    chama_id: uuid.UUID,
    request_id: uuid.UUID,
    admin: User,
    sms: SmsSender,
    now: datetime | None = None,
) -> OtpSent:
    """Send the calling admin a fresh one-time code for this request (FR-013, R7).

    Any unused code of theirs for the request is superseded. Only the HMAC is stored.
    """
    now = _now(now)
    chama, request = _locked_request(db, chama_id, request_id)
    _persist_expired(db, chama, now)
    try:
        _check_can_decide(db, chama, request, admin, now)
    except RequestNotPending:
        db.commit()
        raise
    previous = _live_code(db, request.id, admin.id)
    if previous is not None:
        previous.superseded_at = now
        db.flush()
    code = rules.generate_code()
    otp = ChamaOtp(
        request_id=request.id,
        admin_user_id=admin.id,
        code_hmac=rules.hash_code(get_settings().otp_secret, request.id, admin.id, code),
        issued_at=now,
        expires_at=now + rules.OTP_TTL,
    )
    db.add(otp)
    db.flush()
    record_audit(
        db,
        actor_type="user",
        actor_id=admin.id,
        action="chama.otp_issued",
        entity_type="chama_request",
        entity_id=str(request.id),
        details={
            "chama_id": str(chama.id),
            "request_id": str(request.id),
            "admin_user_id": str(admin.id),
            "superseded_previous": previous is not None,
        },
    )
    payee_name = request.payee.name
    amount = request.amount
    db.commit()
    sms.send(
        admin.phone_e164,
        admin.full_name.split()[0] if admin.full_name.split() else admin.full_name,
        f"{chama.name}: code {code} approves TZS {amount:,} to {payee_name}. Valid 5 min.",
        recipient_id=str(admin.id),
    )
    return OtpSent(sent_to=rules.mask_destination(admin.phone_e164), expires_at=otp.expires_at)


def _code_failure(
    db: Session, chama: Chama, request: DisbursementRequest, admin: User, otp: ChamaOtp
) -> Exception:
    """Count a wrong or late code, commit it, and return the error to raise."""
    otp.attempts = min(otp.attempts + 1, rules.OTP_MAX_ATTEMPTS)
    db.flush()
    details = {
        "chama_id": str(chama.id),
        "request_id": str(request.id),
        "admin_user_id": str(admin.id),
        "attempts": otp.attempts,
    }
    record_audit(
        db,
        actor_type="user",
        actor_id=admin.id,
        action="chama.otp_failed",
        entity_type="chama_request",
        entity_id=str(request.id),
        details=details,
    )
    locked = otp.attempts >= rules.OTP_MAX_ATTEMPTS
    if locked:
        record_audit(
            db,
            actor_type="user",
            actor_id=admin.id,
            action="chama.otp_locked",
            entity_type="chama_request",
            entity_id=str(request.id),
            details=details,
        )
    db.commit()
    if locked:
        return CodeLocked()
    return InvalidCode(rules.OTP_MAX_ATTEMPTS - otp.attempts)


def decide(
    db: Session,
    *,
    chama_id: uuid.UUID,
    request_id: uuid.UUID,
    admin: User,
    decision: str,
    code: str,
    reason: str | None = None,
    now: datetime | None = None,
) -> DisbursementRequest:
    """Approve or reject with a one-time code; execute or close when the outcome is decided.

    Raises ChamaRuleError (code format, reason), ChamaNotFound, RequestNotFound, NotChamaAdmin,
    RequesterCannotDecide, RequestNotPending, AlreadyDecided, InvalidCode, CodeLocked,
    PayeeNoLongerVerified or InsufficientAvailable.
    """
    now = _now(now)
    if decision not in ("approve", "reject"):
        raise ChamaRuleError("Decision must be approve or reject")
    code = rules.validate_code_format(code)
    if decision == "reject":
        reason = rules.validate_text(reason or "", "Reason", 3, 500)
    else:
        reason = None

    chama, request = _locked_request(db, chama_id, request_id)
    _persist_expired(db, chama, now)
    try:
        _check_can_decide(db, chama, request, admin, now)
    except RequestNotPending:
        db.commit()  # keep a just-persisted expiry
        raise

    otp = _live_code(db, request.id, admin.id)
    if otp is None:
        db.commit()
        raise InvalidCode(0)
    if otp.attempts >= rules.OTP_MAX_ATTEMPTS:
        db.commit()
        raise CodeLocked
    secret = get_settings().otp_secret
    if now >= otp.expires_at or not rules.check_code(
        secret, request.id, admin.id, code, otp.code_hmac
    ):
        raise _code_failure(db, chama, request, admin, otp)

    otp.used_at = now
    db.add(
        ChamaDecision(
            request_id=request.id,
            admin_user_id=admin.id,
            decision=decision,
            reason=reason,
            decided_at=now,
        )
    )
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AlreadyDecided from None

    admin_ids = live_admin_ids(db, chama.id)
    eligible, approvals, rejections = _tally(db, request, admin_ids)
    outcome = rules.request_outcome(chama.quorum, eligible, approvals, rejections)
    record_audit(
        db,
        actor_type="user",
        actor_id=admin.id,
        action="chama.request_approved" if decision == "approve" else "chama.request_rejected",
        entity_type="chama_request",
        entity_id=str(request.id),
        details={
            "chama_id": str(chama.id),
            "request_id": str(request.id),
            "admin_user_id": str(admin.id),
            "reason": reason,
            "approvals": approvals,
            "rejections": rejections,
            "quorum": chama.quorum,
            "outcome": outcome.value,
        },
    )
    if outcome is Outcome.EXECUTE:
        try:
            _execute(db, chama, request, now, "user", admin.id, approvals)
        except PayeeNoLongerVerified:
            db.commit()  # the decision stands and the request is cancelled
            raise
        except InsufficientAvailable:
            db.rollback()
            raise
    elif outcome is Outcome.REJECT:
        _close(
            db,
            request,
            status=RequestStatus.REJECTED,
            reason=CloseReason.QUORUM_UNREACHABLE,
            closed_at=now,
        )
    db.commit()
    db.refresh(request)
    return request


def cancel_request(
    db: Session,
    *,
    chama_id: uuid.UUID,
    request_id: uuid.UUID,
    user: User,
    now: datetime | None = None,
) -> DisbursementRequest:
    """The requester withdraws their own pending request."""
    now = _now(now)
    chama, request = _locked_request(db, chama_id, request_id)
    _persist_expired(db, chama, now)
    if request.requested_by_id != user.id:
        db.commit()
        raise NotRequester
    if request.status != RequestStatus.PENDING.value:
        db.commit()
        raise RequestNotPending
    _cancel(db, request, CloseReason.REQUESTER_CANCELLED, now, "user", user.id)
    db.commit()
    db.refresh(request)
    return request


def expire_requests(db: Session, now: datetime | None = None) -> int:
    """Persist `expired` for every overdue pending request, Chama by Chama (operator command)."""
    now = _now(now)
    chama_ids = sorted(
        set(
            db.scalars(
                select(DisbursementRequest.chama_id).where(
                    DisbursementRequest.status == RequestStatus.PENDING.value,
                    DisbursementRequest.expires_at <= now,
                )
            )
        )
    )
    total = 0
    for chama_id in chama_ids:
        chama = _lock_chama(db, chama_id)
        total += _persist_expired(db, chama, now)
        db.commit()
    return total


def list_requests(
    db: Session, chama_id: uuid.UUID, status: str | None = None, now: datetime | None = None
) -> list[DisbursementRequest]:
    """Newest first. `status` filters on the effective status."""
    now = _now(now)
    rows = list(
        db.scalars(
            select(DisbursementRequest)
            .where(DisbursementRequest.chama_id == chama_id)
            .order_by(DisbursementRequest.created_at.desc())
        )
    )
    if status is not None:
        rows = [r for r in rows if effective_status(r, now).value == status]
    return rows


# ---- views ---------------------------------------------------------------------------------


def is_platform_admin(user: User) -> bool:
    return Role.PLATFORM_ADMIN.value in user.roles


def chamas_for(db: Session, user: User) -> list[Chama]:
    """Chamas where `user` is a live admin or member; all of them for a platform admin."""
    stmt = select(Chama).order_by(Chama.created_at)
    if not is_platform_admin(user):
        stmt = stmt.where(
            or_(
                Chama.id.in_(
                    select(ChamaAdmin.chama_id).where(
                        ChamaAdmin.user_id == user.id, ChamaAdmin.removed_at.is_(None)
                    )
                ),
                Chama.id.in_(
                    select(ChamaMember.chama_id).where(
                        ChamaMember.user_id == user.id, ChamaMember.removed_at.is_(None)
                    )
                ),
            )
        )
    return list(db.scalars(stmt))


def visible_chama(db: Session, chama_id: uuid.UUID, user: User) -> Chama | None:
    chama = get_chama(db, chama_id)
    if chama is None:
        return None
    if is_platform_admin(user):
        return chama
    if live_admin(db, chama.id, user.id) or live_member(db, chama.id, user.id):
        return chama
    return None


@dataclass(frozen=True, slots=True)
class Figures:
    pool_balance: int
    reserved: int
    available: int
    total_disbursed: int


def figures(db: Session, chama: Chama, now: datetime | None = None) -> Figures:
    now = _now(now)
    balance = pool_balance(db, chama)
    pending = [(r.amount, r.expires_at) for r in _pending_requests(db, chama.id)]
    return Figures(
        pool_balance=balance,
        reserved=sum(a for a, exp in pending if now < exp),
        available=rules.available_balance(balance, pending, now),
        total_disbursed=total_disbursed(db, chama.id),
    )


def contributions(db: Session, chama_id: uuid.UUID) -> dict[uuid.UUID, int]:
    """Σ deposits per member (one grouped query)."""
    rows = db.execute(
        select(ChamaDeposit.member_user_id, func.sum(ChamaDeposit.amount))
        .where(ChamaDeposit.chama_id == chama_id)
        .group_by(ChamaDeposit.member_user_id)
    ).all()
    return {uid: int(total) for uid, total in rows}


def deposits_of(db: Session, chama_id: uuid.UUID, user_id: uuid.UUID) -> list[ChamaDeposit]:
    return list(
        db.scalars(
            select(ChamaDeposit)
            .where(ChamaDeposit.chama_id == chama_id, ChamaDeposit.member_user_id == user_id)
            .order_by(ChamaDeposit.created_at.desc())
        )
    )


def member_rows(db: Session, chama_id: uuid.UUID) -> list[ChamaMember]:
    """Every membership row, live first then removed, oldest first within each."""
    return list(
        db.scalars(
            select(ChamaMember)
            .where(ChamaMember.chama_id == chama_id)
            .order_by(ChamaMember.removed_at.is_not(None), ChamaMember.added_at)
        )
    )


def active_chama_number(
    db: Session, chama_id: uuid.UUID, user_id: uuid.UUID
) -> ControlNumber | None:
    return db.scalars(
        select(ControlNumber).where(
            ControlNumber.chama_id == chama_id,
            ControlNumber.tenant_user_id == user_id,
            ControlNumber.is_active.is_(True),
        )
    ).one_or_none()


@dataclass(frozen=True, slots=True)
class RequestView:
    request: DisbursementRequest
    status: RequestStatus
    approvals: int
    eligible: int
    my_role: str


def request_views(
    db: Session,
    chama: Chama,
    requests: Iterable[DisbursementRequest],
    viewer: User,
    now: datetime | None = None,
) -> list[RequestView]:
    now = _now(now)
    admin_ids = live_admin_ids(db, chama.id)
    views = []
    for request in requests:
        eligible_ids = admin_ids - {request.requested_by_id}
        decided_by = {d.admin_user_id for d in request.decisions}
        approvals = sum(
            1
            for d in request.decisions
            if d.decision == "approve" and d.admin_user_id in eligible_ids
        )
        status = effective_status(request, now)
        if request.requested_by_id == viewer.id:
            role = "requester"
        elif viewer.id in decided_by:
            role = "decided"
        elif viewer.id in eligible_ids and status is RequestStatus.PENDING:
            role = "can_decide"
        else:
            role = "none"
        views.append(
            RequestView(
                request=request,
                status=status,
                approvals=approvals,
                eligible=len(eligible_ids),
                my_role=role,
            )
        )
    return views
