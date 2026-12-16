"""DB-level rent-to-own guarantees, exercised with raw SQL that bypasses the app."""

import uuid

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

pytestmark = pytest.mark.usefixtures("connection")


def _user(conn: Connection, phone: str, role: str) -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO users (full_name, phone_e164, password_hash, roles) "
            "VALUES ('Raw User', :p, 'x', ARRAY[:r]) RETURNING id"
        ),
        {"p": phone, "r": role},
    ).scalar_one()


def _account(conn: Connection, code: str) -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO ledger_accounts (code, name, type) "
            "VALUES (:c, 'raw', 'liability') RETURNING id"
        ),
        {"c": code},
    ).scalar_one()


@pytest.fixture
def parties(connection: Connection) -> dict:
    return {
        "tenant": _user(connection, "+255712000001", "tenant"),
        "tenant2": _user(connection, "+255712000002", "tenant"),
        "landlord": _user(connection, "+255754000001", "landlord"),
        "rent": _account(connection, "2300-RAW"),
    }


def _agreement(conn: Connection, p: dict, **over) -> uuid.UUID:
    values = {
        "t": p["tenant"],
        "l": p["landlord"],
        "label": "Raw plot 1",
        "price": 1_000_000,
        "rent": 10_000,
        "escrow": _account(conn, f"2200-{uuid.uuid4().hex[:12]}"),
        "rp": p["rent"],
        "active": True,
    }
    values.update(over)
    return conn.execute(
        text(
            "INSERT INTO rto_agreements (tenant_user_id, landlord_user_id, property_label, "
            "purchase_price, monthly_rent, start_date, fees_from, is_active, escrow_account_id, "
            "rent_payable_account_id, created_by_type) VALUES (:t, :l, :label, :price, :rent, "
            "'2027-01-05', '2027-01-05', :active, :escrow, :rp, 'operator') RETURNING id"
        ),
        values,
    ).scalar_one()


def _raises(conn: Connection, sql: str, match: str, params: dict | None = None) -> None:
    sp = conn.begin_nested()
    with pytest.raises(DBAPIError, match=match):
        conn.execute(text(sql), params or {})
    sp.rollback()


# ---- agreements ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE rto_agreements SET purchase_price = 2000000",
        "UPDATE rto_agreements SET monthly_rent = 1",
        "UPDATE rto_agreements SET start_date = '2027-02-01'",
        "UPDATE rto_agreements SET property_label = 'Other plot'",
        "UPDATE rto_agreements SET tenant_user_id = landlord_user_id",
    ],
)
def test_agreement_terms_are_immutable(connection: Connection, parties, sql: str) -> None:
    _agreement(connection, parties)
    _raises(connection, sql, "only is_active may change")


def test_agreement_cannot_be_deleted_or_truncated(connection: Connection, parties) -> None:
    _agreement(connection, parties)
    _raises(connection, "DELETE FROM rto_agreements", "cannot be deleted")
    _raises(connection, "TRUNCATE rto_agreements CASCADE", "is append-only")


def test_is_active_may_change(connection: Connection, parties) -> None:
    a = _agreement(connection, parties)
    connection.execute(text("UPDATE rto_agreements SET is_active = false WHERE id = :a"), {"a": a})
    assert (
        connection.execute(
            text("SELECT is_active FROM rto_agreements WHERE id = :a"), {"a": a}
        ).scalar_one()
        is False
    )


def test_one_active_agreement_per_tenant(connection: Connection, parties) -> None:
    _agreement(connection, parties, active=False)
    _agreement(connection, parties)  # inactive + active is fine
    sp = connection.begin_nested()
    with pytest.raises(DBAPIError, match="uq_rto_agreements_active_tenant"):
        _agreement(connection, parties)
    sp.rollback()


@pytest.mark.parametrize(
    ("over", "match"),
    [
        ({"l": "tenant"}, "ck_rto_agreements_distinct_parties"),
        ({"rent": 1_000_000}, "ck_rto_agreements_rent"),
        ({"price": 0, "rent": 0}, "ck_rto_agreements_"),
        ({"label": "  x "}, "ck_rto_agreements_label"),
    ],
)
def test_agreement_checks(connection: Connection, parties, over: dict, match: str) -> None:
    if over.get("l") == "tenant":
        over = {**over, "l": parties["tenant"]}
    sp = connection.begin_nested()
    with pytest.raises(DBAPIError, match=match):
        _agreement(connection, parties, **over)
    sp.rollback()


# ---- splits --------------------------------------------------------------------------------


def _entry(conn: Connection, source_type: str = "rto_split") -> uuid.UUID:
    ref = f"raw:{uuid.uuid4()}"
    conn.execute(text("SET CONSTRAINTS ALL DEFERRED"))
    entry = conn.execute(
        text(
            "INSERT INTO journal_entries (description, source_type, source_ref, actor_type) "
            "VALUES ('raw split', :st, :r, 'system') RETURNING id"
        ),
        {"st": source_type, "r": ref},
    ).scalar_one()
    a, b = _account(conn, f"RA-{ref[-8:]}"), _account(conn, f"RB-{ref[-8:]}")
    for acct, side in ((a, "D"), (b, "C")):
        conn.execute(
            text("INSERT INTO postings (entry_id, account_id, side, amount) VALUES (:e,:a,:s,5)"),
            {"e": entry, "a": acct, "s": side},
        )
    conn.execute(text("SET CONSTRAINTS ALL IMMEDIATE"))
    return entry


def _event(conn: Connection) -> uuid.UUID:
    entry = _entry(conn, "mobile_money_receipt")
    return conn.execute(
        text(
            "INSERT INTO payment_events (provider, provider_txn_id, amount, currency, "
            "payer_masked, outcome, journal_entry_id, payload_sha256) VALUES ('mock', :t, 5, "
            "'TZS', '2557****23', 'suspense', :e, repeat('0', 64)) RETURNING id"
        ),
        {"t": f"RAW-{uuid.uuid4().hex[:8]}", "e": entry},
    ).scalar_one()


def _split(conn: Connection, agreement, kind: str, event) -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO rto_splits (agreement_id, kind, payment_event_id, source_amount, "
            "journal_entry_id, actor_type, payer_user_id) VALUES (:a, :k, :ev, 5, :e, 'system', "
            "(SELECT tenant_user_id FROM rto_agreements WHERE id = :a)) RETURNING id"
        ),
        {"a": agreement, "k": kind, "ev": event, "e": _entry(conn)},
    ).scalar_one()


def test_splits_are_append_only(connection: Connection, parties) -> None:
    a = _agreement(connection, parties)
    _split(connection, a, "payment", _event(connection))
    for sql in (
        "UPDATE rto_splits SET source_amount = 6",
        "DELETE FROM rto_splits",
        "TRUNCATE rto_splits",
    ):
        _raises(connection, sql, "is append-only")


def test_split_kind_and_event_rules(connection: Connection, parties) -> None:
    a = _agreement(connection, parties)
    for kind, event in (("payment", None), ("apply", _event(connection))):
        sp = connection.begin_nested()
        with pytest.raises(DBAPIError, match="ck_rto_splits_event"):
            _split(connection, a, kind, event)
        sp.rollback()
    event = _event(connection)
    _split(connection, a, "payment", event)
    sp = connection.begin_nested()
    with pytest.raises(DBAPIError, match="uq_rto_splits_event"):
        _split(connection, a, "payment", event)
    sp.rollback()


def test_journal_accepts_rto_split_source_only(connection: Connection) -> None:
    _entry(connection, "rto_split")
    sp = connection.begin_nested()
    with pytest.raises(DBAPIError, match="ck_journal_entries_source_type"):
        _entry(connection, "rto_magic")
    sp.rollback()
