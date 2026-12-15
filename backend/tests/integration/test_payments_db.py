"""DB-level payments guarantees, via raw SQL that bypasses the app (constitution I, IV)."""

import uuid

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.usefixtures("connection")

SHA = "a" * 64


def _savepoint_raises(conn: Connection, sql: str, match: str, **params) -> None:
    sp = conn.begin_nested()
    with pytest.raises(DBAPIError, match=match):
        conn.execute(text(sql), params)
    sp.rollback()


def _user(conn: Connection, phone: str) -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO users (full_name, phone_e164, password_hash, roles) "
            "VALUES ('Raw User', :p, 'x', ARRAY['tenant']) RETURNING id"
        ),
        {"p": phone},
    ).scalar_one()


def _account(conn: Connection, code: str, type_: str = "liability") -> uuid.UUID:
    return conn.execute(
        text("INSERT INTO ledger_accounts (code, name, type) VALUES (:c, :n, :t) RETURNING id"),
        {"c": code, "n": f"Acct {code}", "t": type_},
    ).scalar_one()


def _entry(conn: Connection, ref: str, source_type: str = "mobile_money_receipt") -> uuid.UUID:
    clearing = conn.execute(text("SELECT id FROM ledger_accounts WHERE code='1100'")).scalar_one()
    suspense = conn.execute(text("SELECT id FROM ledger_accounts WHERE code='2900'")).scalar_one()
    conn.execute(text("SET CONSTRAINTS ALL DEFERRED"))  # an earlier IMMEDIATE would check too early
    e = conn.execute(
        text(
            "INSERT INTO journal_entries (description, source_type, source_ref, actor_type) "
            "VALUES ('raw sql', :t, :r, 'system') RETURNING id"
        ),
        {"t": source_type, "r": ref},
    ).scalar_one()
    for account, side in ((clearing, "D"), (suspense, "C")):
        conn.execute(
            text("INSERT INTO postings (entry_id, account_id, side, amount) VALUES (:e,:a,:s,10)"),
            {"e": e, "a": account, "s": side},
        )
    conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    return e


def _event(conn: Connection, txn: str, entry: uuid.UUID | None, outcome: str = "suspense", **kw):
    params = {
        "txn": txn,
        "entry": entry,
        "outcome": outcome,
        "reason": kw.get("reason"),
        "cn": kw.get("cn"),
        "amount": kw.get("amount", 10),
        "currency": kw.get("currency", "TZS"),
        "sha": SHA,
    }
    return conn.execute(
        text(
            "INSERT INTO payment_events (provider, provider_txn_id, amount, currency, "
            "payer_masked, outcome, reject_reason, control_number_id, journal_entry_id, "
            "payload_sha256) VALUES ('mock', :txn, :amount, :currency, 'unknown', :outcome, "
            ":reason, :cn, :entry, :sha) RETURNING id"
        ),
        params,
    ).scalar_one()


@pytest.fixture
def control(connection: Connection) -> uuid.UUID:
    tenant = _user(connection, "+255712000001")
    account = _account(connection, "2100-RAW1")
    return connection.execute(
        text(
            "INSERT INTO control_numbers (number, tenant_user_id, receipts_account_id) "
            "VALUES ('900000000001', :t, :a) RETURNING id"
        ),
        {"t": tenant, "a": account},
    ).scalar_one()


@pytest.fixture
def allocated(connection: Connection) -> uuid.UUID:
    event = _event(connection, "EV-1", _entry(connection, "mock:EV-1"))
    tenant = _user(connection, "+255712000002")
    alloc_entry = _entry(connection, "alloc:EV-1", "suspense_allocation")
    connection.execute(
        text(
            "INSERT INTO suspense_allocations (payment_event_id, tenant_user_id, note, "
            "journal_entry_id, actor_type) VALUES (:e, :t, 'note', :j, 'operator')"
        ),
        {"e": event, "t": tenant, "j": alloc_entry},
    )
    return event


# ---- append-only ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE payment_events SET amount = 1",
        "DELETE FROM payment_events",
        "TRUNCATE payment_events CASCADE",
        "UPDATE suspense_allocations SET note = 'edited'",
        "DELETE FROM suspense_allocations",
        "TRUNCATE suspense_allocations",
        "TRUNCATE control_numbers CASCADE",
    ],
)
def test_events_and_allocations_are_append_only(
    connection: Connection, allocated, sql: str
) -> None:
    _savepoint_raises(connection, sql, "is append-only")


def test_second_allocation_rejected(connection: Connection, allocated) -> None:
    tenant = _user(connection, "+255712000003")
    entry = _entry(connection, "alloc:EV-1-again", "suspense_allocation")
    _savepoint_raises(
        connection,
        "INSERT INTO suspense_allocations (payment_event_id, tenant_user_id, note, "
        "journal_entry_id, actor_type) VALUES (:e, :t, 'again', :j, 'operator')",
        "uq_suspense_allocations_event",
        e=allocated,
        t=tenant,
        j=entry,
    )


def test_duplicate_provider_txn_rejected(connection: Connection) -> None:
    _event(connection, "DUP", _entry(connection, "mock:DUP"))
    sp = connection.begin_nested()
    with pytest.raises(DBAPIError, match="uq_payment_events_provider_txn"):
        _event(connection, "DUP", None, "rejected", reason="x")
    sp.rollback()


# ---- control numbers -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE control_numbers SET number = '900000000019'",
        "UPDATE control_numbers SET tenant_user_id = gen_random_uuid()",
        "DELETE FROM control_numbers",
    ],
)
def test_control_number_identity_is_immutable(connection: Connection, control, sql) -> None:
    _savepoint_raises(connection, sql, "control_numbers")


def test_control_number_can_be_deactivated(connection: Connection, control) -> None:
    connection.execute(
        text("UPDATE control_numbers SET is_active = false WHERE id = :i"), {"i": control}
    )
    assert (
        connection.execute(
            text("SELECT is_active FROM control_numbers WHERE id = :i"), {"i": control}
        ).scalar_one()
        is False
    )


def test_one_active_number_per_tenant(connection: Connection, control) -> None:
    tenant, account = connection.execute(
        text("SELECT tenant_user_id, receipts_account_id FROM control_numbers WHERE id = :i"),
        {"i": control},
    ).one()
    insert = (
        "INSERT INTO control_numbers (number, tenant_user_id, receipts_account_id) "
        "VALUES ('900000000019', :t, :a)"
    )
    _savepoint_raises(connection, insert, "uq_control_numbers_active_tenant", t=tenant, a=account)
    # once the old number is inactive, a new one may be issued
    connection.execute(
        text("UPDATE control_numbers SET is_active = false WHERE id = :i"), {"i": control}
    )
    connection.execute(text(insert), {"t": tenant, "a": account})


def test_control_number_format(connection: Connection, control) -> None:
    tenant = _user(connection, "+255712000004")
    account = _account(connection, "2100-RAW2")
    _savepoint_raises(
        connection,
        "INSERT INTO control_numbers (number, tenant_user_id, receipts_account_id) "
        "VALUES ('90000000000X', :t, :a)",
        "ck_control_numbers_number",
        t=tenant,
        a=account,
    )


# ---- event consistency ---------------------------------------------------------------------


def test_event_consistency_checks(connection: Connection, control) -> None:
    entry = _entry(connection, "mock:CK")

    def bad(match: str, **kw) -> None:
        sp = connection.begin_nested()
        with pytest.raises(DBAPIError, match=match):
            _event(connection, **kw)
        sp.rollback()

    bad("ck_payment_events_entry", txn="R1", entry=None, outcome="suspense")
    bad("ck_payment_events_entry", txn="R2", entry=entry, outcome="rejected", reason="x")
    bad("ck_payment_events_reject_reason", txn="R3", entry=None, outcome="rejected")
    bad("ck_payment_events_match", txn="R4", entry=entry, outcome="matched")
    bad("ck_payment_events_match", txn="R5", entry=entry, outcome="suspense", cn=control)
    bad("ck_payment_events_money", txn="R6", entry=entry, outcome="suspense", currency="USD")
    bad("ck_payment_events_amount", txn="R7", entry=None, outcome="rejected", reason="x", amount=0)
    # valid rows
    _event(connection, "OK-M", entry, "matched", cn=control)
    _event(connection, "OK-R", None, "rejected", reason="bad amount", amount=None, currency=None)


# ---- journal source types ------------------------------------------------------------------


def test_new_source_types_accepted_unknown_rejected(connection: Connection) -> None:
    _entry(connection, "mock:ST-1", "mobile_money_receipt")
    _entry(connection, "alloc:ST-1", "suspense_allocation")
    _savepoint_raises(
        connection,
        "INSERT INTO journal_entries (description, source_type, source_ref, actor_type) "
        "VALUES ('bad', 'bogus', 'X', 'system')",
        "ck_journal_entries_source_type",
    )


def test_suspense_account_seeded(connection: Connection) -> None:
    row = connection.execute(
        text("SELECT name, type, owner_user_id FROM ledger_accounts WHERE code = '2900'")
    ).one()
    assert tuple(row) == ("Unallocated receipts", "liability", None)
