"""Ledger operations: the single write path for journal entries.

Later phases (payments intake, RTO split, ...) post through `post_entry` with their own
source_type. The DB independently enforces balance and immutability (migration 0002).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.ledger import (
    DEBIT_NORMAL,
    AccountType,
    LedgerRuleError,
    Line,
    Side,
    SourceType,
    mirror,
    payload_key,
    signed_balance,
    totals,
    validate_lines,
)
from app.models.ledger import JournalEntry, LedgerAccount, Posting
from app.models.user import User
from app.services.audit import ActorType, record_audit

_BALANCE_CONSTRAINTS = "postings_balanced, journal_entries_balanced"


class DuplicateAccountCodeError(Exception):
    pass


class OwnerNotFoundError(Exception):
    pass


class AccountUnavailableError(LedgerRuleError):
    def __init__(self, account_id: uuid.UUID):
        super().__init__(f"Account not found or inactive: {account_id}")
        self.account_id = account_id


class IdempotencyConflictError(Exception):
    pass


class EntryNotFoundError(Exception):
    pass


class AlreadyReversedError(Exception):
    pass


class CannotReverseReversalError(Exception):
    pass


# ---- accounts ------------------------------------------------------------------------------


def create_account(
    db: Session,
    *,
    code: str,
    name: str,
    type_: AccountType | str,
    owner_user_id: uuid.UUID | None,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> LedgerAccount:
    account_type = AccountType(type_)
    if owner_user_id is not None and db.get(User, owner_user_id) is None:
        raise OwnerNotFoundError
    account = LedgerAccount(
        code=code, name=name, type=account_type.value, owner_user_id=owner_user_id
    )
    try:
        with db.begin_nested():
            db.add(account)
            db.flush()
    except IntegrityError as exc:
        raise DuplicateAccountCodeError from exc
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="ledger.account_created",
        entity_type="ledger_account",
        entity_id=str(account.id),
        details={
            "code": code,
            "type": account_type.value,
            "has_owner": owner_user_id is not None,
        },
    )
    db.commit()
    db.refresh(account)
    return account


def get_account(db: Session, account_id: uuid.UUID) -> LedgerAccount | None:
    return db.get(LedgerAccount, account_id)


def get_account_by_code(db: Session, code: str) -> LedgerAccount | None:
    return db.scalars(select(LedgerAccount).where(LedgerAccount.code == code)).one_or_none()


def list_accounts(db: Session, owner_id: uuid.UUID | None = None) -> list[LedgerAccount]:
    """All accounts, or only those owned by `owner_id`."""
    stmt = select(LedgerAccount).order_by(LedgerAccount.code)
    if owner_id is not None:
        stmt = stmt.where(LedgerAccount.owner_user_id == owner_id)
    return list(db.scalars(stmt))


def _sums_by_account(db: Session, account_ids: Sequence[uuid.UUID] | None = None):
    """{account_id: (debits, credits)} computed from postings."""
    stmt = select(
        Posting.account_id,
        func.coalesce(func.sum(Posting.amount).filter(Posting.side == Side.DEBIT.value), 0),
        func.coalesce(func.sum(Posting.amount).filter(Posting.side == Side.CREDIT.value), 0),
    ).group_by(Posting.account_id)
    if account_ids is not None:
        if not account_ids:
            return {}
        stmt = stmt.where(Posting.account_id.in_(account_ids))
    return {row[0]: (int(row[1]), int(row[2])) for row in db.execute(stmt)}


def balances_for(db: Session, accounts: Sequence[LedgerAccount]) -> dict[uuid.UUID, int]:
    """Balance of each account in its normal direction."""
    sums = _sums_by_account(db, [a.id for a in accounts])
    return {a.id: signed_balance(a.type, *sums.get(a.id, (0, 0))) for a in accounts}


# ---- posting -------------------------------------------------------------------------------


def _find_by_source(db: Session, source_type: str, source_ref: str) -> JournalEntry | None:
    return db.scalars(
        select(JournalEntry).where(
            JournalEntry.source_type == source_type, JournalEntry.source_ref == source_ref
        )
    ).one_or_none()


def _lines_of(entry: JournalEntry) -> list[Line]:
    return [Line(p.account_id, Side(p.side), p.amount) for p in entry.postings]


def _resolve_replay(entry: JournalEntry, description: str, lines: Sequence[Line]) -> JournalEntry:
    if payload_key(entry.description, _lines_of(entry)) != payload_key(description, lines):
        raise IdempotencyConflictError
    return entry


def _check_accounts_active(db: Session, lines: Sequence[Line]) -> None:
    ids = {line.account_id for line in lines}
    active = set(
        db.scalars(
            select(LedgerAccount.id).where(
                LedgerAccount.id.in_(ids), LedgerAccount.is_active.is_(True)
            )
        )
    )
    for line in lines:
        if line.account_id not in active:
            raise AccountUnavailableError(line.account_id)


def _insert_entry(
    db: Session,
    *,
    lines: Sequence[Line],
    description: str,
    source_type: SourceType,
    source_ref: str,
    reverses_entry_id: uuid.UUID | None,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> JournalEntry:
    """Insert entry + postings inside a savepoint and make the DB verify balance right away.

    The balance triggers are explicitly DEFERRED first (an earlier IMMEDIATE in the same
    transaction would otherwise check after the first line) and set IMMEDIATE after the flush,
    so a DB-level rejection surfaces here rather than at COMMIT.
    """
    entry = JournalEntry(
        description=description,
        source_type=source_type.value,
        source_ref=source_ref,
        reverses_entry_id=reverses_entry_id,
        actor_type=actor_type,
        actor_id=actor_id,
    )
    with db.begin_nested():
        db.execute(text(f"SET CONSTRAINTS {_BALANCE_CONSTRAINTS} DEFERRED"))
        db.add(entry)
        db.flush()
        for line in lines:
            db.add(
                Posting(
                    entry_id=entry.id,
                    account_id=line.account_id,
                    side=Side(line.side).value,
                    amount=line.amount,
                )
            )
        db.flush()
        db.execute(text(f"SET CONSTRAINTS {_BALANCE_CONSTRAINTS} IMMEDIATE"))
    db.refresh(entry)
    return entry


def post_entry(
    db: Session,
    *,
    lines: Sequence[Line],
    description: str,
    source_type: SourceType = SourceType.MANUAL_ADJUSTMENT,
    source_ref: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    commit: bool = True,
) -> tuple[JournalEntry, bool]:
    """Post a balanced entry. Returns (entry, created); created is False for an exact replay.

    With commit=False the entry and its audit row are flushed but the caller owns the commit,
    so related writes (payment event, RTO split, ...) land in the same transaction.

    Raises LedgerRuleError (incl. AccountUnavailableError) or IdempotencyConflictError.
    """
    description = description.strip()
    source_ref = source_ref.strip()
    validate_lines(lines)

    existing = _find_by_source(db, source_type.value, source_ref)
    if existing is not None:
        return _resolve_replay(existing, description, lines), False

    _check_accounts_active(db, lines)
    try:
        entry = _insert_entry(
            db,
            lines=lines,
            description=description,
            source_type=source_type,
            source_ref=source_ref,
            reverses_entry_id=None,
            actor_type=actor_type,
            actor_id=actor_id,
        )
    except IntegrityError:
        # Lost a race on uq_journal_entries_source: treat like a replay.
        existing = _find_by_source(db, source_type.value, source_ref)
        if existing is None:
            raise
        return _resolve_replay(existing, description, lines), False

    debits, _ = totals(lines)
    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="ledger.entry_posted",
        entity_type="journal_entry",
        entity_id=str(entry.id),
        details={
            "entry_no": entry.entry_no,
            "source_type": source_type.value,
            "source_ref": source_ref,
            "total": debits,
        },
    )
    if commit:
        db.commit()
    else:
        db.flush()
    return entry, True


def reverse_entry(
    db: Session,
    *,
    entry_id: uuid.UUID,
    reason: str,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
) -> JournalEntry:
    original = db.get(JournalEntry, entry_id)
    if original is None:
        raise EntryNotFoundError
    if original.source_type == SourceType.REVERSAL.value:
        raise CannotReverseReversalError
    if reversed_by_map(db, [original.id]):
        raise AlreadyReversedError

    try:
        reversal = _insert_entry(
            db,
            lines=mirror(_lines_of(original)),
            description=reason.strip(),
            source_type=SourceType.REVERSAL,
            source_ref=f"reversal-of-{original.entry_no}",
            reverses_entry_id=original.id,
            actor_type=actor_type,
            actor_id=actor_id,
        )
    except IntegrityError as exc:
        if reversed_by_map(
            db, [original.id]
        ):  # a concurrent reversal won uq_journal_entries_reverses
            raise AlreadyReversedError from exc
        raise

    record_audit(
        db,
        actor_type=actor_type,
        actor_id=actor_id,
        action="ledger.entry_reversed",
        entity_type="journal_entry",
        entity_id=str(original.id),
        details={
            "entry_no": original.entry_no,
            "reversal_entry_no": reversal.entry_no,
            "reason": reason.strip(),
        },
    )
    db.commit()
    return reversal


# ---- queries -------------------------------------------------------------------------------


def get_entry(db: Session, entry_id: uuid.UUID) -> JournalEntry | None:
    return db.get(JournalEntry, entry_id)


def get_entry_by_no(db: Session, entry_no: int) -> JournalEntry | None:
    return db.scalars(select(JournalEntry).where(JournalEntry.entry_no == entry_no)).one_or_none()


def list_entries(db: Session, *, limit: int, offset: int) -> tuple[list[JournalEntry], int]:
    total = db.scalar(select(func.count()).select_from(JournalEntry)) or 0
    items = db.scalars(
        select(JournalEntry).order_by(JournalEntry.entry_no.desc()).limit(limit).offset(offset)
    )
    return list(items), total


def reversed_by_map(db: Session, entry_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, uuid.UUID]:
    """{original_entry_id: reversal_entry_id} for the given entries that were reversed."""
    if not entry_ids:
        return {}
    rows = db.execute(
        select(JournalEntry.reverses_entry_id, JournalEntry.id).where(
            JournalEntry.reverses_entry_id.in_(entry_ids)
        )
    )
    return {original: reversal for original, reversal in rows}


@dataclass(frozen=True, slots=True)
class StatementRow:
    entry_id: uuid.UUID
    entry_no: int
    posted_at: datetime
    description: str
    side: str
    amount: int
    running_balance: int


def account_statement(
    db: Session, account: LedgerAccount, *, limit: int, offset: int
) -> tuple[list[StatementRow], int]:
    """Postings on `account`, newest first, each with the balance right after it."""
    sign = 1 if AccountType(account.type) in DEBIT_NORMAL else -1
    sql = text(
        """
        SELECT * FROM (
            SELECT e.id AS entry_id, e.entry_no, e.posted_at, e.description, p.side, p.amount,
                   :sign * SUM(CASE WHEN p.side = 'D' THEN p.amount ELSE -p.amount END)
                       OVER (ORDER BY e.posted_at, e.entry_no, p.id
                             ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS running_balance,
                   e.posted_at AS sort_at, p.id AS posting_id
              FROM postings p
              JOIN journal_entries e ON e.id = p.entry_id
             WHERE p.account_id = :account
        ) s
        ORDER BY s.sort_at DESC, s.entry_no DESC, s.posting_id DESC
        LIMIT :limit OFFSET :offset
        """
    )
    rows = db.execute(
        sql, {"sign": sign, "account": account.id, "limit": limit, "offset": offset}
    ).mappings()
    items = [
        StatementRow(
            entry_id=r["entry_id"],
            entry_no=r["entry_no"],
            posted_at=r["posted_at"],
            description=r["description"],
            side=r["side"],
            amount=int(r["amount"]),
            running_balance=int(r["running_balance"]),
        )
        for r in rows
    ]
    total = (
        db.scalar(select(func.count()).select_from(Posting).where(Posting.account_id == account.id))
        or 0
    )
    return items, total


@dataclass(frozen=True, slots=True)
class TrialBalanceRow:
    account: LedgerAccount
    debits: int
    credits: int
    balance: int


def trial_balance(db: Session) -> tuple[list[TrialBalanceRow], int, int]:
    sums = _sums_by_account(db)
    rows = []
    for account in list_accounts(db):
        debits, credits = sums.get(account.id, (0, 0))
        rows.append(
            TrialBalanceRow(account, debits, credits, signed_balance(account.type, debits, credits))
        )
    total_debits = sum(r.debits for r in rows)
    total_credits = sum(r.credits for r in rows)
    return rows, total_debits, total_credits
