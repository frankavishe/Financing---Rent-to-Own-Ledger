import uuid
from collections.abc import Sequence

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.db.session import get_db
from app.domain.ledger import LedgerRuleError, Line, Side, totals
from app.domain.roles import Role
from app.models.ledger import JournalEntry, LedgerAccount
from app.models.user import User
from app.schemas.ledger import (
    AccountIn,
    AccountOut,
    EntryIn,
    EntryOut,
    EntryPage,
    Money,
    PostingOut,
    ReverseIn,
    StatementLine,
    StatementOut,
    TrialBalanceOut,
    TrialBalanceRow,
)
from app.services import ledger as ledger_service

router = APIRouter(prefix="/ledger", tags=["ledger"])

require_admin = require_roles(Role.PLATFORM_ADMIN)


def _is_admin(user: User) -> bool:
    return Role.PLATFORM_ADMIN.value in user.roles


def _not_found(what: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{what} not found")


# ---- mapping -------------------------------------------------------------------------------


def _account_out(account: LedgerAccount, balance: int) -> AccountOut:
    return AccountOut(
        id=account.id,
        code=account.code,
        name=account.name,
        type=account.type,
        currency=account.currency,
        owner_user_id=account.owner_user_id,
        is_active=account.is_active,
        created_at=account.created_at,
        balance=Money.tzs(balance),
    )


def _entries_out(db: Session, entries: Sequence[JournalEntry]) -> list[EntryOut]:
    reversed_by = ledger_service.reversed_by_map(db, [e.id for e in entries])
    out = []
    for e in entries:
        debits, _ = totals([Line(p.account_id, Side(p.side), p.amount) for p in e.postings])
        out.append(
            EntryOut(
                id=e.id,
                entry_no=e.entry_no,
                posted_at=e.posted_at,
                description=e.description,
                source_type=e.source_type,
                source_ref=e.source_ref,
                reverses_entry_id=e.reverses_entry_id,
                reversed_by_entry_id=reversed_by.get(e.id),
                actor_type=e.actor_type,
                actor_id=e.actor_id,
                total=Money.tzs(debits),
                postings=[
                    PostingOut(
                        account_id=p.account_id,
                        account_code=p.account.code,
                        account_name=p.account.name,
                        side=p.side,
                        amount=Money.tzs(p.amount),
                    )
                    for p in e.postings
                ],
            )
        )
    return out


def _visible_account(db: Session, user: User, account_id: uuid.UUID) -> LedgerAccount:
    """The account if the user may see it; otherwise 404 (existence is not revealed)."""
    account = ledger_service.get_account(db, account_id)
    if account is None or not (_is_admin(user) or account.owner_user_id == user.id):
        raise _not_found("Account")
    return account


# ---- accounts ------------------------------------------------------------------------------


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[AccountOut]:
    accounts = ledger_service.list_accounts(db, owner_id=None if _is_admin(user) else user.id)
    balances = ledger_service.balances_for(db, accounts)
    return [_account_out(a, balances[a.id]) for a in accounts]


@router.post("/accounts", response_model=AccountOut, status_code=status.HTTP_201_CREATED)
def create_account(
    body: AccountIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> AccountOut:
    try:
        account = ledger_service.create_account(
            db,
            code=body.code,
            name=body.name,
            type_=body.type,
            owner_user_id=body.owner_user_id,
            actor_type="user",
            actor_id=admin.id,
        )
    except ledger_service.DuplicateAccountCodeError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Account code already exists"
        ) from None
    except ledger_service.OwnerNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="owner_user_id: user not found",
        ) from None
    return _account_out(account, 0)


@router.get("/accounts/{account_id}", response_model=StatementOut)
def account_statement(
    account_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StatementOut:
    account = _visible_account(db, user, account_id)
    rows, total = ledger_service.account_statement(db, account, limit=limit, offset=offset)
    balance = ledger_service.balances_for(db, [account])[account.id]
    return StatementOut(
        account=_account_out(account, balance),
        lines=[
            StatementLine(
                entry_id=r.entry_id,
                entry_no=r.entry_no,
                posted_at=r.posted_at,
                description=r.description,
                side=r.side,
                amount=Money.tzs(r.amount),
                running_balance=Money.tzs(r.running_balance),
            )
            for r in rows
        ],
        total_lines=total,
        limit=limit,
        offset=offset,
    )


# ---- entries -------------------------------------------------------------------------------


@router.get("/entries", response_model=EntryPage)
def list_entries(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> EntryPage:
    entries, total = ledger_service.list_entries(db, limit=limit, offset=offset)
    return EntryPage(items=_entries_out(db, entries), total=total, limit=limit, offset=offset)


@router.get("/entries/{entry_id}", response_model=EntryOut)
def get_entry(
    entry_id: uuid.UUID, _: User = Depends(require_admin), db: Session = Depends(get_db)
) -> EntryOut:
    entry = ledger_service.get_entry(db, entry_id)
    if entry is None:
        raise _not_found("Entry")
    return _entries_out(db, [entry])[0]


@router.post(
    "/entries",
    response_model=EntryOut,
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "Identical replay of an existing reference"}},
)
def post_entry(
    body: EntryIn,
    response: Response,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> EntryOut:
    lines = [Line(line.account_id, line.side, line.amount) for line in body.lines]
    try:
        entry, created = ledger_service.post_entry(
            db,
            lines=lines,
            description=body.description,
            source_ref=body.reference,
            actor_type="user",
            actor_id=admin.id,
        )
    except LedgerRuleError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from None
    except ledger_service.IdempotencyConflictError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Reference already used for a different entry",
        ) from None
    if not created:
        response.status_code = status.HTTP_200_OK
    return _entries_out(db, [entry])[0]


@router.post(
    "/entries/{entry_id}/reverse", response_model=EntryOut, status_code=status.HTTP_201_CREATED
)
def reverse_entry(
    entry_id: uuid.UUID,
    body: ReverseIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> EntryOut:
    try:
        reversal = ledger_service.reverse_entry(
            db, entry_id=entry_id, reason=body.reason, actor_type="user", actor_id=admin.id
        )
    except ledger_service.EntryNotFoundError:
        raise _not_found("Entry") from None
    except ledger_service.AlreadyReversedError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Entry already reversed"
        ) from None
    except ledger_service.CannotReverseReversalError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="A reversal cannot be reversed"
        ) from None
    return _entries_out(db, [reversal])[0]


# ---- trial balance -------------------------------------------------------------------------


@router.get("/trial-balance", response_model=TrialBalanceOut)
def trial_balance(
    _: User = Depends(require_admin), db: Session = Depends(get_db)
) -> TrialBalanceOut:
    rows, total_debits, total_credits = ledger_service.trial_balance(db)
    return TrialBalanceOut(
        rows=[
            TrialBalanceRow(
                account_id=r.account.id,
                code=r.account.code,
                name=r.account.name,
                type=r.account.type,
                debits=Money.tzs(r.debits),
                credits=Money.tzs(r.credits),
                balance=Money.tzs(r.balance),
            )
            for r in rows
        ],
        total_debits=Money.tzs(total_debits),
        total_credits=Money.tzs(total_credits),
        balanced=total_debits == total_credits,
    )
