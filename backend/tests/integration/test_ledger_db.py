"""DB-level ledger guarantees, exercised with raw SQL that bypasses the app (constitution I, IV)."""

import uuid

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError, IntegrityError

pytestmark = pytest.mark.usefixtures("connection")


def _account(conn: Connection, code: str, type_: str = "asset") -> uuid.UUID:
    return conn.execute(
        text("INSERT INTO ledger_accounts (code, name, type) VALUES (:c, :n, :t) RETURNING id"),
        {"c": code, "n": f"Acct {code}", "t": type_},
    ).scalar_one()


def _entry(conn: Connection, ref: str) -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO journal_entries (description, source_type, source_ref, actor_type) "
            "VALUES ('raw sql', 'manual_adjustment', :r, 'operator') RETURNING id"
        ),
        {"r": ref},
    ).scalar_one()


def _posting(conn: Connection, entry: uuid.UUID, account: uuid.UUID, side: str, amount: int):
    conn.execute(
        text("INSERT INTO postings (entry_id, account_id, side, amount) VALUES (:e, :a, :s, :m)"),
        {"e": entry, "a": account, "s": side, "m": amount},
    )


def _check_now(conn: Connection) -> None:
    conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))


@pytest.fixture
def two_accounts(connection: Connection) -> tuple[uuid.UUID, uuid.UUID]:
    return _account(connection, "DB-A"), _account(connection, "DB-B", "liability")


def _savepoint_raises(conn: Connection, fn, match: str) -> None:
    sp = conn.begin_nested()
    with pytest.raises(DBAPIError, match=match):
        fn()
    sp.rollback()


# ---- balance enforcement -------------------------------------------------------------------


def test_balanced_entry_is_accepted(connection: Connection, two_accounts) -> None:
    a, b = two_accounts
    e = _entry(connection, "OK-1")
    _posting(connection, e, a, "D", 500)
    _posting(connection, e, b, "C", 500)
    _check_now(connection)  # no error


def test_unbalanced_entry_rejected(connection: Connection, two_accounts) -> None:
    a, b = two_accounts

    def run():
        e = _entry(connection, "BAD-1")
        _posting(connection, e, a, "D", 500)
        _posting(connection, e, b, "C", 400)
        _check_now(connection)

    _savepoint_raises(connection, run, "is unbalanced")


def test_single_posting_rejected(connection: Connection, two_accounts) -> None:
    a, _ = two_accounts

    def run():
        e = _entry(connection, "BAD-2")
        _posting(connection, e, a, "D", 500)
        _check_now(connection)

    _savepoint_raises(connection, run, "is unbalanced")


def test_entry_without_postings_rejected(connection: Connection) -> None:
    def run():
        _entry(connection, "BAD-3")
        _check_now(connection)

    _savepoint_raises(connection, run, "is unbalanced")


def test_real_commit_rejects_unbalanced_entry(engine: Engine) -> None:
    """Without SET CONSTRAINTS the deferred trigger fires at COMMIT; nothing persists."""
    ref = f"COMMIT-{uuid.uuid4()}"
    with engine.connect() as conn:
        e = _entry(conn, ref)
        seeded = conn.execute(
            text("SELECT id FROM ledger_accounts WHERE code = '1100'")
        ).scalar_one()
        _posting(conn, e, seeded, "D", 999)
        with pytest.raises(IntegrityError, match="is unbalanced"):
            conn.commit()
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT count(*) FROM journal_entries WHERE source_ref = :r"), {"r": ref}
        ).scalar_one()
        assert found == 0


# ---- append-only ---------------------------------------------------------------------------


@pytest.fixture
def posted(connection: Connection, two_accounts) -> uuid.UUID:
    a, b = two_accounts
    e = _entry(connection, "POSTED-1")
    _posting(connection, e, a, "D", 700)
    _posting(connection, e, b, "C", 700)
    _check_now(connection)
    return e


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE journal_entries SET description = 'edited'",
        "DELETE FROM journal_entries",
        "TRUNCATE journal_entries CASCADE",
        "UPDATE postings SET amount = 1",
        "DELETE FROM postings",
        "TRUNCATE postings",
    ],
)
def test_entries_and_postings_are_append_only(connection: Connection, posted, sql: str) -> None:
    _savepoint_raises(connection, lambda: connection.execute(text(sql)), "is append-only")


# ---- accounts ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sql", "match"),
    [
        ("UPDATE ledger_accounts SET code = 'NEW' WHERE code = 'DB-A'", "code is immutable"),
        ("UPDATE ledger_accounts SET type = 'expense' WHERE code = 'DB-A'", "type is immutable"),
        (
            "UPDATE ledger_accounts SET owner_user_id = gen_random_uuid() WHERE code = 'DB-A'",
            "owner_user_id is immutable",
        ),
        ("DELETE FROM ledger_accounts WHERE code = 'DB-A'", "cannot be deleted"),
        ("TRUNCATE ledger_accounts CASCADE", "is append-only"),
    ],
)
def test_account_identity_is_immutable(connection: Connection, two_accounts, sql, match) -> None:
    _savepoint_raises(connection, lambda: connection.execute(text(sql)), match)


def test_account_name_and_active_flag_can_change(connection: Connection, two_accounts) -> None:
    connection.execute(
        text("UPDATE ledger_accounts SET name = 'Renamed', is_active = false WHERE code = 'DB-A'")
    )
    row = connection.execute(
        text("SELECT name, is_active FROM ledger_accounts WHERE code = 'DB-A'")
    ).one()
    assert tuple(row) == ("Renamed", False)


def test_only_tzs_and_positive_amounts(connection: Connection, posted, two_accounts) -> None:
    a, _ = two_accounts
    _savepoint_raises(
        connection,
        lambda: connection.execute(
            text(
                "INSERT INTO ledger_accounts (code, name, type, currency) "
                "VALUES ('USD1','Usd','asset','USD')"
            )
        ),
        "ck_ledger_accounts_currency",
    )
    _savepoint_raises(
        connection, lambda: _posting(connection, posted, a, "D", 0), "ck_postings_amount_positive"
    )
    _savepoint_raises(
        connection, lambda: _posting(connection, posted, a, "X", 5), "ck_postings_side"
    )


# ---- caller-owned commit (Phase 004, research R1) ------------------------------------------


def test_post_entry_without_commit_rolls_back_with_caller(engine: Engine) -> None:
    """commit=False leaves the entry (and its audit row) to the caller's transaction."""
    from sqlalchemy.orm import Session

    from app.domain.ledger import Line, Side
    from app.services import ledger as ledger_service

    ref = f"NOCOMMIT-{uuid.uuid4()}"
    with Session(engine) as db:
        clearing = ledger_service.get_account_by_code(db, "1100")
        suspense = ledger_service.get_account_by_code(db, "2900")
        entry, created = ledger_service.post_entry(
            db,
            lines=[Line(clearing.id, Side.DEBIT, 10), Line(suspense.id, Side.CREDIT, 10)],
            description="not committed",
            source_ref=ref,
            actor_type="operator",
            actor_id=None,
            commit=False,
        )
        assert created and entry.entry_no > 0
        db.rollback()
    with engine.connect() as conn:
        found = conn.execute(
            text("SELECT count(*) FROM journal_entries WHERE source_ref = :r"), {"r": ref}
        ).scalar_one()
        audits = conn.execute(
            text("SELECT count(*) FROM audit_log WHERE details->>'source_ref' = :r"), {"r": ref}
        ).scalar_one()
    assert (found, audits) == (0, 0)
