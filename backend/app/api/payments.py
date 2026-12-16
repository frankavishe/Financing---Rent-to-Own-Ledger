import uuid
from collections.abc import Sequence

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.adapters.payments import get_mock_provider
from app.api.deps import get_current_user, require_roles
from app.core.config import get_settings
from app.db.session import get_db
from app.domain.chama import ChamaRuleError
from app.domain.payments import PaymentStatus
from app.domain.phone import normalize_tz_phone
from app.domain.roles import Role
from app.models.chama import Chama
from app.models.payments import ControlNumber, PaymentEvent
from app.models.user import User
from app.schemas.chama import AllocateChamaIn
from app.schemas.ledger import Money
from app.schemas.payments import (
    AllocateIn,
    ControlNumberOut,
    IngestResult,
    IssueControlNumberIn,
    PaymentEventOut,
    PaymentEventPage,
    SimulateIn,
)
from app.services import chama as chama_service
from app.services import payments as payments_service
from app.services import rto as rto_service
from app.services import users as user_service

router = APIRouter(prefix="/payments", tags=["payments"])

require_admin = require_roles(Role.PLATFORM_ADMIN)

_422 = status.HTTP_422_UNPROCESSABLE_CONTENT


# ---- mapping -------------------------------------------------------------------------------


def _control_out(control: ControlNumber) -> ControlNumberOut:
    return ControlNumberOut(
        id=control.id,
        number=control.number,
        tenant_user_id=control.tenant_user_id,
        tenant_name=control.tenant.full_name,
        receipts_account_id=control.receipts_account_id,
        receipts_account_code=control.receipts_account.code,
        is_active=control.is_active,
        created_at=control.created_at,
    )


def _event_out(event: PaymentEvent, split_entry_no: int | None = None) -> PaymentEventOut:
    return PaymentEventOut(
        id=event.id,
        provider=event.provider,
        provider_txn_id=event.provider_txn_id,
        control_number_raw=event.control_number_raw,
        amount=Money.tzs(event.amount) if event.amount is not None else None,
        payer_masked=event.payer_masked,
        provider_paid_at=event.provider_paid_at,
        received_at=event.received_at,
        status=payments_service.event_status(event),
        reject_reason=event.reject_reason,
        tenant_user_id=payments_service.credited_tenant_id(event),
        entry_no=event.journal_entry.entry_no if event.journal_entry else None,
        allocation_entry_no=(
            event.allocation.journal_entry.entry_no if event.allocation is not None else None
        ),
        split_entry_no=split_entry_no,
    )


def _events_out(db: Session, events: Sequence[PaymentEvent]) -> list[PaymentEventOut]:
    splits = rto_service.split_entry_nos(db, [e.id for e in events])
    return [_event_out(e, splits.get(e.id)) for e in events]


def _ingest_out(db: Session, result: payments_service.IngestOutcome) -> IngestResult:
    splits = rto_service.split_entry_nos(db, [result.event.id])
    control = result.event.control_number
    chama = db.get(Chama, control.chama_id) if control and control.chama_id else None
    return IngestResult(
        event_id=result.event.id,
        outcome=result.outcome,
        duplicate=result.duplicate,
        mismatch=result.mismatch,
        entry_no=result.entry_no,
        split_entry_no=splits.get(result.event.id),
        chama_name=chama.name if chama else None,
    )


def _user_by_phone(db: Session, raw_phone: str) -> User:
    try:
        phone = normalize_tz_phone(raw_phone)
    except ValueError as exc:
        raise HTTPException(status_code=_422, detail=str(exc)) from None
    user = user_service.get_by_phone(db, phone)
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    return user


_NOT_TENANT = HTTPException(status_code=_422, detail="User is not a tenant")


# ---- provider webhook ----------------------------------------------------------------------


@router.post(
    "/webhooks/mock",
    response_model=IngestResult,
    responses={
        401: {"description": "Invalid signature"},
        400: {"description": "Malformed notification"},
    },
)
async def mock_webhook(request: Request, db: Session = Depends(get_db)) -> IngestResult:
    """Mock mobile-money provider notification. Authenticated by HMAC signature only."""
    raw = await request.body()
    try:
        result = payments_service.ingest(db, get_mock_provider(), raw, request.headers)
    except payments_service.InvalidSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid signature"
        ) from None
    except payments_service.MalformedNotificationError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Malformed notification"
        ) from None
    return _ingest_out(db, result)


# ---- control numbers -----------------------------------------------------------------------


@router.post(
    "/control-numbers",
    response_model=ControlNumberOut,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "The tenant already had an active control number"}},
)
def issue_control_number(
    body: IssueControlNumberIn,
    response: Response,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ControlNumberOut:
    tenant = _user_by_phone(db, body.phone)
    try:
        control, created = payments_service.issue_control_number(
            db, tenant=tenant, actor_type="user", actor_id=admin.id
        )
    except payments_service.NotATenantError:
        raise _NOT_TENANT from None
    if not created:
        response.status_code = status.HTTP_200_OK
    return _control_out(control)


@router.get("/control-numbers/me", response_model=ControlNumberOut)
def my_control_number(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> ControlNumberOut:
    control = payments_service.active_control_number(db, user.id)
    if control is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No control number issued"
        )
    return _control_out(control)


@router.get("/receipts/me", response_model=PaymentEventPage)
def my_receipts(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaymentEventPage:
    events, total = payments_service.my_receipts(db, user, limit=limit, offset=offset)
    return PaymentEventPage(items=_events_out(db, events), total=total, limit=limit, offset=offset)


# ---- payments desk -------------------------------------------------------------------------


@router.get("/events", response_model=PaymentEventPage)
def list_events(
    status_: PaymentStatus | None = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PaymentEventPage:
    events, total = payments_service.list_events(db, status=status_, limit=limit, offset=offset)
    return PaymentEventPage(
        items=_events_out(db, events),
        total=total,
        limit=limit,
        offset=offset,
        simulator_enabled=get_settings().simulator_enabled,
    )


@router.post(
    "/events/{event_id}/allocate",
    response_model=PaymentEventOut,
    status_code=status.HTTP_201_CREATED,
)
def allocate(
    event_id: uuid.UUID,
    body: AllocateIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PaymentEventOut:
    if db.get(PaymentEvent, event_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found")
    tenant = _user_by_phone(db, body.tenant_phone)
    try:
        event = payments_service.allocate_suspense(
            db,
            event_id=event_id,
            tenant=tenant,
            note=body.note,
            actor_type="user",
            actor_id=admin.id,
        )
    except payments_service.PaymentNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found"
        ) from None
    except payments_service.AlreadyAllocatedError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Payment already allocated"
        ) from None
    except payments_service.NotInSuspenseError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only suspense payments can be allocated",
        ) from None
    except payments_service.NotATenantError:
        raise _NOT_TENANT from None
    return _event_out(event, rto_service.split_entry_nos(db, [event.id]).get(event.id))


@router.post("/events/{event_id}/allocate-chama", response_model=PaymentEventOut)
def allocate_to_chama(
    event_id: uuid.UUID,
    body: AllocateChamaIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> PaymentEventOut:
    """Credit a suspense payment to a Chama member's contribution (phase 007)."""
    try:
        event = payments_service.allocate_suspense_to_chama(
            db,
            event_id=event_id,
            chama_id=body.chama_id,
            member_id=body.user_id,
            note=body.note,
            actor_type="user",
            actor_id=admin.id,
        )
    except payments_service.PaymentNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found"
        ) from None
    except chama_service.ChamaNotFound:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Chama not found"
        ) from None
    except chama_service.NotMember:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Not a member of this Chama"
        ) from None
    except payments_service.AlreadyAllocatedError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Payment already allocated"
        ) from None
    except payments_service.NotInSuspenseError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only suspense payments can be allocated",
        ) from None
    except ChamaRuleError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from None
    return _event_out(event)


@router.post("/simulate", response_model=IngestResult)
def simulate(
    body: SimulateIn, _: User = Depends(require_admin), db: Session = Depends(get_db)
) -> IngestResult:
    """Development only: sign a mock notification and process it like a real one."""
    try:
        result = payments_service.simulate(
            db,
            get_mock_provider(),
            enabled=get_settings().simulator_enabled,
            control_number=body.control_number,
            amount=body.amount,
            txn_id=body.transaction_id,
        )
    except payments_service.SimulatorDisabledError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Simulator disabled"
        ) from None
    return _ingest_out(db, result)
