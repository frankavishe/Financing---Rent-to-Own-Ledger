"""Chama escrow API (`/chama`, `/payees`; contracts/api.md).

A Chama the caller cannot see is 404, not 403, so its existence is not revealed. Responses
never include phone numbers or codes; payout destinations only reach platform admins.
"""

import uuid
from datetime import UTC, datetime
from typing import Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.adapters.sms import get_sms_sender
from app.api.deps import get_current_user, require_roles
from app.core.config import get_settings
from app.db.session import get_db
from app.domain.chama import ChamaRuleError
from app.domain.phone import normalize_tz_phone
from app.domain.roles import Role
from app.models.chama import Chama, DisbursementRequest, Payee
from app.models.user import User
from app.schemas.chama import (
    ChamaDetail,
    ChamaSummary,
    CodeIn,
    CreateChamaIn,
    CreatePayeeIn,
    CreateRequestIn,
    DecisionOut,
    DepositOut,
    MemberRowOut,
    MyMembershipOut,
    OtpSentOut,
    PayeeOut,
    PayeeRefOut,
    PhoneBody,
    QuorumIn,
    RejectIn,
    RequestOut,
    RevokeIn,
    SmsOut,
)
from app.schemas.ledger import Money
from app.schemas.rto import PartyOut
from app.services import chama as chama_service
from app.services import users as user_service

router = APIRouter(prefix="/chama", tags=["chama"])
payees_router = APIRouter(prefix="/payees", tags=["chama"])

require_platform_admin = require_roles(Role.PLATFORM_ADMIN)

_422 = status.HTTP_422_UNPROCESSABLE_CONTENT
_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chama not found")

# Refusals and their contract messages. InsufficientAvailable and InvalidCode carry extra
# fields and are handled in `_fail`.
_ERRORS: dict[type[Exception], tuple[int, str]] = {
    chama_service.ChamaNotFound: (404, "Chama not found"),
    chama_service.DuplicateChamaName: (409, "A Chama with that name already exists"),
    chama_service.DuplicateAdmin: (_422, "Each admin phone must be a different person"),
    chama_service.NotChamaAdmin: (403, "Only admins of this Chama can do this"),
    chama_service.AlreadyAdmin: (409, "Already an admin"),
    chama_service.AdminRemovalBlocked: (
        409,
        "Removing this admin would make the quorum unreachable",
    ),
    chama_service.AlreadyMember: (409, "Already a member"),
    chama_service.NotMember: (404, "Not a member of this Chama"),
    chama_service.PayeeNotFound: (404, "Payee not found"),
    chama_service.PayeeNotVerified: (409, "Payee is not verified"),
    chama_service.PayeeRevoked: (409, "Payee is revoked"),
    chama_service.RequestNotFound: (404, "Request not found"),
    chama_service.RequestNotPending: (409, "Request is not pending"),
    chama_service.RequesterCannotDecide: (
        403,
        "You created this request; other admins must approve it",
    ),
    chama_service.NotRequester: (403, "Only the requester can cancel this request"),
    chama_service.AlreadyDecided: (409, "You have already decided"),
    chama_service.PayeeNoLongerVerified: (409, "Payee is no longer verified"),
    chama_service.CodeLocked: (400, "Code locked; request a new one"),
}
_HANDLED = (
    *_ERRORS,
    chama_service.RoleMissing,
    chama_service.InsufficientAvailable,
    chama_service.InvalidCode,
    ChamaRuleError,
)


def _fail(exc: Exception) -> NoReturn | JSONResponse:
    """Translate a service refusal into the contract's response."""
    if isinstance(exc, chama_service.InsufficientAvailable):
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "detail": "Amount exceeds the available balance",
                "available": Money.tzs(exc.available).model_dump(),
            },
        )
    if isinstance(exc, chama_service.InvalidCode):
        return JSONResponse(
            status_code=status.HTTP_400_BAD_REQUEST,
            content={"detail": "Invalid or expired code", "attempts_left": exc.attempts_left},
        )
    if isinstance(exc, chama_service.RoleMissing):
        raise HTTPException(status_code=_422, detail=exc.message) from None
    if isinstance(exc, ChamaRuleError):
        raise HTTPException(status_code=_422, detail=str(exc)) from None
    code, message = _ERRORS[type(exc)]
    raise HTTPException(status_code=code, detail=message) from None


def _now() -> datetime:
    return datetime.now(UTC)


def _user_by_phone(db: Session, raw_phone: str) -> User:
    try:
        phone = normalize_tz_phone(raw_phone)
    except ValueError as exc:
        raise HTTPException(status_code=_422, detail=str(exc)) from None
    user = user_service.get_by_phone(db, phone)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No user with that phone")
    return user


def _visible(db: Session, chama_id: uuid.UUID, user: User) -> Chama:
    chama = chama_service.visible_chama(db, chama_id, user)
    if chama is None:
        raise _NOT_FOUND
    return chama


def require_chama_admin(
    chama_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> User:
    """A live admin of this Chama. Others who can see it get 403; anyone else 404."""
    chama = _visible(db, chama_id, user)
    if chama_service.live_admin(db, chama.id, user.id) is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Only admins of this Chama can do this"
        )
    return user


# ---- mapping -------------------------------------------------------------------------------


def _party(user: User) -> PartyOut:
    return PartyOut(user_id=user.id, name=user.full_name)


def _payee_out(payee: Payee, viewer: User) -> PayeeOut:
    return PayeeOut(
        id=payee.id,
        name=payee.name,
        kind=payee.kind,  # type: ignore[arg-type]
        destination_kind=payee.destination_kind,  # type: ignore[arg-type]
        destination_masked=payee.destination_masked,
        status=payee.status,  # type: ignore[arg-type]
        destination=payee.destination if chama_service.is_platform_admin(viewer) else None,
    )


def _request_out(view: chama_service.RequestView, quorum: int) -> RequestOut:
    r: DisbursementRequest = view.request
    return RequestOut(
        id=r.id,
        payee=PayeeRefOut(
            id=r.payee.id,
            name=r.payee.name,
            kind=r.payee.kind,  # type: ignore[arg-type]
            status=r.payee.status,  # type: ignore[arg-type]
        ),
        amount=Money.tzs(r.amount),
        purpose=r.purpose,
        requested_by=_party(r.requested_by),
        created_at=r.created_at,
        expires_at=r.expires_at,
        status=view.status.value,
        close_reason=r.close_reason
        if r.status != "pending"
        else ("expired" if view.status.value == "expired" else None),
        closed_at=r.closed_at
        if r.status != "pending"
        else (r.expires_at if view.status.value == "expired" else None),
        approvals=view.approvals,
        quorum=quorum,
        eligible_admins=view.eligible,
        decisions=[
            DecisionOut(
                admin=_party(d.admin),
                decision=d.decision,  # type: ignore[arg-type]
                reason=d.reason,
                decided_at=d.decided_at,
            )
            for d in r.decisions
        ],
        entry_no=r.journal_entry.entry_no if r.journal_entry is not None else None,
        my_role=view.my_role,  # type: ignore[arg-type]
    )


def _summary_fields(db: Session, chama: Chama, viewer: User, now: datetime) -> dict:
    figures = chama_service.figures(db, chama, now)
    return {
        "id": chama.id,
        "name": chama.name,
        "quorum": chama.quorum,
        "admin_count": len(chama.admins),
        "member_count": len(chama.members),
        "pool_balance": Money.tzs(figures.pool_balance),
        "available": Money.tzs(figures.available),
        "is_admin": any(a.user_id == viewer.id for a in chama.admins),
        "is_member": any(m.user_id == viewer.id for m in chama.members),
        "_figures": figures,
    }


def _summary(db: Session, chama: Chama, viewer: User, now: datetime) -> ChamaSummary:
    fields = _summary_fields(db, chama, viewer, now)
    fields.pop("_figures")
    return ChamaSummary(**fields)


def _my_membership(db: Session, chama: Chama, viewer: User) -> MyMembershipOut | None:
    if chama_service.live_member(db, chama.id, viewer.id) is None:
        return None
    deposits = chama_service.deposits_of(db, chama.id, viewer.id)
    control = chama_service.active_chama_number(db, chama.id, viewer.id)
    return MyMembershipOut(
        control_number=control.number if control is not None else None,
        contribution=Money.tzs(sum(d.amount for d in deposits)),
        deposits=[
            DepositOut(
                id=d.id,
                amount=Money.tzs(d.amount),
                via=d.via,  # type: ignore[arg-type]
                provider_txn_id=d.payment_event.provider_txn_id,
                received_at=d.payment_event.received_at,
                entry_no=d.journal_entry.entry_no,
            )
            for d in deposits
        ],
    )


def _members(db: Session, chama: Chama, viewer: User, is_admin: bool) -> list[MemberRowOut] | None:
    if not (is_admin or chama_service.is_platform_admin(viewer)):
        return None
    totals = chama_service.contributions(db, chama.id)
    return [
        MemberRowOut(
            user_id=m.user_id,
            name=m.user.full_name,
            contribution=Money.tzs(totals.get(m.user_id, 0)),
            joined_at=m.added_at,
            removed_at=m.removed_at,
        )
        for m in chama_service.member_rows(db, chama.id)
    ]


def _detail(db: Session, chama: Chama, viewer: User) -> ChamaDetail:
    now = _now()
    db.expire_all()  # views read committed state, including the live admin/member lists
    chama = db.get(Chama, chama.id)  # type: ignore[assignment]
    fields = _summary_fields(db, chama, viewer, now)
    figures: chama_service.Figures = fields.pop("_figures")
    requests = chama_service.list_requests(db, chama.id, now=now)
    views = chama_service.request_views(db, chama, requests, viewer, now)
    return ChamaDetail(
        **fields,
        reserved=Money.tzs(figures.reserved),
        total_disbursed=Money.tzs(figures.total_disbursed),
        admins=[_party(a.user) for a in chama.admins],
        my_membership=_my_membership(db, chama, viewer),
        members=_members(db, chama, viewer, fields["is_admin"]),
        requests=[_request_out(v, chama.quorum) for v in views],
    )


def _one_request(db: Session, chama_id: uuid.UUID, request: DisbursementRequest, viewer: User):
    db.expire_all()
    chama = db.get(Chama, chama_id)
    assert chama is not None  # noqa: S101
    req = db.get(DisbursementRequest, request.id)
    view = chama_service.request_views(db, chama, [req], viewer)[0]  # type: ignore[list-item]
    return _request_out(view, chama.quorum)


# ---- dev only (declared before /{chama_id}) ------------------------------------------------


@router.get("/dev/sms-outbox", response_model=list[SmsOut])
def sms_outbox(user: User = Depends(get_current_user)) -> list[SmsOut]:
    """Development only: the one-time codes the mock SMS adapter 'sent'. 404 when disabled."""
    if not get_settings().simulator_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
    recipient = None if chama_service.is_platform_admin(user) else str(user.id)
    return [
        SmsOut(to_masked=m.to_masked, to_name=m.to_name, message=m.message, sent_at=m.sent_at)
        for m in get_sms_sender().messages(recipient)
    ]


# ---- views ---------------------------------------------------------------------------------


@router.get("", response_model=list[ChamaSummary])
def list_chamas(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[ChamaSummary]:
    now = _now()
    return [_summary(db, c, user, now) for c in chama_service.chamas_for(db, user)]


@router.get("/{chama_id}", response_model=ChamaDetail)
def get_chama(
    chama_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ChamaDetail:
    return _detail(db, _visible(db, chama_id, user), user)


# ---- setup (platform_admin) ----------------------------------------------------------------


@router.post("", response_model=ChamaDetail, status_code=status.HTTP_201_CREATED)
def create_chama(
    body: CreateChamaIn,
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    admins = [_user_by_phone(db, phone) for phone in body.admin_phones]
    try:
        chama = chama_service.create_chama(
            db,
            name=body.name,
            admins=admins,
            quorum=body.quorum,
            actor_type="user",
            actor_id=admin.id,
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _detail(db, chama, admin)


@router.post("/{chama_id}/admins", response_model=ChamaDetail)
def add_admin(
    chama_id: uuid.UUID,
    body: PhoneBody,
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    if chama_service.get_chama(db, chama_id) is None:
        raise _NOT_FOUND
    person = _user_by_phone(db, body.phone)
    try:
        chama = chama_service.add_admin(
            db, chama_id=chama_id, user=person, actor_type="user", actor_id=admin.id
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _detail(db, chama, admin)


@router.post("/{chama_id}/admins/{user_id}/remove", response_model=ChamaDetail)
def remove_admin(
    chama_id: uuid.UUID,
    user_id: uuid.UUID,
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    try:
        chama = chama_service.remove_admin(
            db, chama_id=chama_id, user_id=user_id, actor_type="user", actor_id=admin.id
        )
    except chama_service.NotChamaAdmin:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Not an admin of this Chama"
        ) from None
    except _HANDLED as exc:
        return _fail(exc)
    return _detail(db, chama, admin)


@router.post("/{chama_id}/quorum", response_model=ChamaDetail)
def set_quorum(
    chama_id: uuid.UUID,
    body: QuorumIn,
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    try:
        chama = chama_service.set_quorum(
            db, chama_id=chama_id, quorum=body.quorum, actor_type="user", actor_id=admin.id
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _detail(db, chama, admin)


# ---- membership (admins of that Chama) -----------------------------------------------------


@router.post("/{chama_id}/members", response_model=ChamaDetail, status_code=201)
def add_member(
    chama_id: uuid.UUID,
    body: PhoneBody,
    admin: User = Depends(require_chama_admin),
    db: Session = Depends(get_db),
):
    person = _user_by_phone(db, body.phone)
    try:
        chama, _ = chama_service.add_member(
            db, chama_id=chama_id, user=person, actor_type="user", actor_id=admin.id
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _detail(db, chama, admin)


@router.post("/{chama_id}/members/{user_id}/remove", response_model=ChamaDetail)
def remove_member(
    chama_id: uuid.UUID,
    user_id: uuid.UUID,
    admin: User = Depends(require_chama_admin),
    db: Session = Depends(get_db),
):
    try:
        chama = chama_service.remove_member(
            db, chama_id=chama_id, user_id=user_id, actor_type="user", actor_id=admin.id
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _detail(db, chama, admin)


# ---- disbursements (admins of that Chama) --------------------------------------------------


@router.post("/{chama_id}/requests", response_model=RequestOut, status_code=201)
def create_request(
    chama_id: uuid.UUID,
    body: CreateRequestIn,
    admin: User = Depends(require_chama_admin),
    db: Session = Depends(get_db),
):
    try:
        request = chama_service.create_request(
            db,
            chama_id=chama_id,
            admin=admin,
            payee_id=body.payee_id,
            amount=body.amount,
            purpose=body.purpose,
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _one_request(db, chama_id, request, admin)


@router.post("/{chama_id}/requests/{request_id}/otp", response_model=OtpSentOut, status_code=202)
def request_code(
    chama_id: uuid.UUID,
    request_id: uuid.UUID,
    admin: User = Depends(require_chama_admin),
    db: Session = Depends(get_db),
):
    try:
        sent = chama_service.issue_otp(
            db, chama_id=chama_id, request_id=request_id, admin=admin, sms=get_sms_sender()
        )
    except _HANDLED as exc:
        return _fail(exc)
    return OtpSentOut(sent_to=sent.sent_to, expires_at=sent.expires_at)


def _decide(
    db: Session,
    chama_id: uuid.UUID,
    request_id: uuid.UUID,
    admin: User,
    decision: Literal["approve", "reject"],
    code: str,
    reason: str | None,
):
    try:
        request = chama_service.decide(
            db,
            chama_id=chama_id,
            request_id=request_id,
            admin=admin,
            decision=decision,
            code=code,
            reason=reason,
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _one_request(db, chama_id, request, admin)


@router.post("/{chama_id}/requests/{request_id}/approve", response_model=RequestOut)
def approve(
    chama_id: uuid.UUID,
    request_id: uuid.UUID,
    body: CodeIn,
    admin: User = Depends(require_chama_admin),
    db: Session = Depends(get_db),
):
    return _decide(db, chama_id, request_id, admin, "approve", body.code, None)


@router.post("/{chama_id}/requests/{request_id}/reject", response_model=RequestOut)
def reject(
    chama_id: uuid.UUID,
    request_id: uuid.UUID,
    body: RejectIn,
    admin: User = Depends(require_chama_admin),
    db: Session = Depends(get_db),
):
    return _decide(db, chama_id, request_id, admin, "reject", body.code, body.reason)


@router.post("/{chama_id}/requests/{request_id}/cancel", response_model=RequestOut)
def cancel(
    chama_id: uuid.UUID,
    request_id: uuid.UUID,
    admin: User = Depends(require_chama_admin),
    db: Session = Depends(get_db),
):
    try:
        request = chama_service.cancel_request(
            db, chama_id=chama_id, request_id=request_id, user=admin
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _one_request(db, chama_id, request, admin)


# ---- payees --------------------------------------------------------------------------------


@payees_router.get("", response_model=list[PayeeOut])
def list_payees(
    status_filter: Literal["unverified", "verified", "revoked"] | None = Query(
        default=None, alias="status"
    ),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Platform admins see every payee with destinations. Chama admins may list verified
    payees (masked destinations only) to pick one for a request."""
    if not chama_service.is_platform_admin(user):
        if Role.CHAMA_ADMIN.value not in user.roles or status_filter != "verified":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    return [_payee_out(p, user) for p in chama_service.list_payees(db, status_filter)]


@payees_router.post("", response_model=PayeeOut, status_code=201)
def add_payee(
    body: CreatePayeeIn,
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    try:
        payee = chama_service.add_payee(
            db,
            name=body.name,
            kind=body.kind,
            destination_kind=body.destination_kind,
            destination=body.destination,
            actor_type="user",
            actor_id=admin.id,
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _payee_out(payee, admin)


@payees_router.post("/{payee_id}/verify", response_model=PayeeOut)
def verify_payee(
    payee_id: uuid.UUID,
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    try:
        payee = chama_service.verify_payee(
            db, payee_id=payee_id, actor_type="user", actor_id=admin.id
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _payee_out(payee, admin)


@payees_router.post("/{payee_id}/revoke", response_model=PayeeOut)
def revoke_payee(
    payee_id: uuid.UUID,
    body: RevokeIn,
    admin: User = Depends(require_platform_admin),
    db: Session = Depends(get_db),
):
    try:
        payee, _ = chama_service.revoke_payee(
            db, payee_id=payee_id, reason=body.reason, actor_type="user", actor_id=admin.id
        )
    except _HANDLED as exc:
        return _fail(exc)
    return _payee_out(payee, admin)
