"""DB-level guarantees added by migration 0005 (raw SQL, bypassing the services)."""

import uuid

import pytest
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from tests.integration.test_rto_db import _agreement, _entry, _raises, parties  # noqa: F401


def _fee(conn: Connection, agreement, **over) -> uuid.UUID:
    values = {
        "a": agreement,
        "k": 1,
        "due": "2027-01-05",
        "deadline": "2027-01-12",
        "unpaid": 200_000,
        "bps": 500,
        "amount": 10_000,
        "trigger": "check",
    }
    values.update(over)
    return conn.execute(
        text(
            "INSERT INTO rto_late_fees (agreement_id, month_index, due_date, grace_deadline, "
            "unpaid_at_deadline, bps, amount, trigger, actor_type) VALUES (:a, :k, :due, "
            ":deadline, :unpaid, :bps, :amount, :trigger, 'system') RETURNING id"
        ),
        values,
    ).scalar_one()


def _ending(conn: Connection, agreement, **over) -> uuid.UUID:
    values = {
        "a": agreement,
        "outcome": "forfeited",
        "reason": "three months unpaid",
        "escrow": 2_000_000,
        "rent": 600_000,
        "fees": 30_000,
        "tl": 630_000,
        "tt": 1_370_000,
        "short": 0,
        "e": None,
    }
    values.update(over)
    if values["e"] is None and values["escrow"] > 0:
        values["e"] = _entry(conn)
    return conn.execute(
        text(
            "INSERT INTO rto_agreement_endings (agreement_id, outcome, reason, escrow_balance, "
            "rent_owed, fees_owed, to_landlord, to_tenant, shortfall, journal_entry_id, "
            "actor_type) VALUES (:a, :outcome, :reason, :escrow, :rent, :fees, :tl, :tt, :short, "
            ":e, 'operator') RETURNING id"
        ),
        values,
    ).scalar_one()


def _check_fails(conn: Connection, fn, *args, **kw) -> None:
    sp = conn.begin_nested()
    with pytest.raises((IntegrityError, DBAPIError)):
        fn(conn, *args, **kw)
    sp.rollback()


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE rto_agreements SET grace_days = 10",
        "UPDATE rto_agreements SET late_fee_bps = 100",
        "UPDATE rto_agreements SET default_after_months = 5",
        "UPDATE rto_agreements SET fees_from = '2030-01-01'",
    ],
)
def test_late_terms_are_immutable(connection: Connection, parties, sql: str) -> None:  # noqa: F811
    _agreement(connection, parties)
    _raises(connection, sql, "only is_active may change")


def test_is_active_still_toggles(connection: Connection, parties) -> None:  # noqa: F811
    a = _agreement(connection, parties)
    connection.execute(text("UPDATE rto_agreements SET is_active = false WHERE id = :a"), {"a": a})


@pytest.mark.parametrize(
    "column_value",
    [
        ("grace_days", -1),
        ("grace_days", 29),
        ("late_fee_bps", 2501),
        ("late_fee_bps", -1),
        ("default_after_months", 0),
        ("default_after_months", 13),
    ],
)
def test_late_term_bounds(connection: Connection, parties, column_value) -> None:  # noqa: F811
    column, value = column_value
    a = _agreement(connection, parties)
    columns = (
        "tenant_user_id, landlord_user_id, property_label, purchase_price, monthly_rent, "
        f"start_date, fees_from, {column}, is_active, escrow_account_id, "
        "rent_payable_account_id, created_by_type"
    )
    source = (
        "tenant_user_id, landlord_user_id, 'Other', 2000000, 1000, start_date, fees_from, "
        f"{value}, false, rent_payable_account_id, rent_payable_account_id, 'operator'"
    )
    sql = (
        f"INSERT INTO rto_agreements ({columns}) SELECT {source} FROM rto_agreements WHERE id = :a"  # noqa: S608, E501 - fixed test values
    )
    sp = connection.begin_nested()
    with pytest.raises(DBAPIError, match="ck_rto_agreements_"):
        connection.execute(text(sql), {"a": a})
    sp.rollback()


def test_late_fees_are_append_only_and_unique(connection: Connection, parties) -> None:  # noqa: F811
    a = _agreement(connection, parties)
    _fee(connection, a)
    for sql in (
        "UPDATE rto_late_fees SET amount = 1",
        "DELETE FROM rto_late_fees",
        "TRUNCATE rto_late_fees",
    ):
        _raises(connection, sql, "is append-only")
    _check_fails(connection, _fee, a)  # same month again
    _check_fails(connection, _fee, a, k=2, due="2027-02-05", deadline="2027-02-12", amount=0)
    _check_fails(
        connection, _fee, a, k=3, due="2027-03-05", deadline="2027-03-12", amount=300_000
    )  # more than unpaid
    _check_fails(connection, _fee, a, k=4, due="2027-04-05", deadline="2027-04-12", trigger="cron")


def test_endings_are_append_only_and_add_up(connection: Connection, parties) -> None:  # noqa: F811
    a = _agreement(connection, parties)
    b = _agreement(connection, parties, active=False)
    _check_fails(connection, _ending, a, tt=1_000_000)  # landlord + tenant != escrow
    _check_fails(connection, _ending, a, tl=500_000, tt=1_500_000)  # landlord not min(...)
    _check_fails(connection, _ending, a, short=1)
    _check_fails(connection, _ending, a, escrow=0, tl=0, tt=0, short=630_000, e=_entry(connection))
    _check_fails(connection, _ending, a, outcome="paused")
    _check_fails(connection, _ending, a, reason="  ")
    _ending(connection, a)
    _check_fails(connection, _ending, a)  # one ending per agreement
    _ending(connection, b, escrow=0, tl=0, tt=0, short=630_000)  # no entry when escrow is 0
    for sql in (
        "UPDATE rto_agreement_endings SET reason = 'x'",
        "DELETE FROM rto_agreement_endings",
        "TRUNCATE rto_agreement_endings CASCADE",
    ):
        _raises(connection, sql, "is append-only")


def test_split_fee_cannot_be_negative(connection: Connection, parties) -> None:  # noqa: F811
    from tests.integration.test_rto_db import _event

    a = _agreement(connection, parties)
    sp = connection.begin_nested()
    with pytest.raises(IntegrityError, match="ck_rto_splits_fee"):
        connection.execute(
            text(
                "INSERT INTO rto_splits (agreement_id, kind, payment_event_id, source_amount, "
                "fee, journal_entry_id, actor_type, payer_user_id) VALUES (:a, 'payment', :ev, 5, "
                "-1, :e, 'system', (SELECT tenant_user_id FROM rto_agreements WHERE id = :a))"
            ),
            {"a": a, "ev": _event(connection), "e": _entry(connection)},
        )
    sp.rollback()


def test_settlement_source_type_is_allowed(connection: Connection) -> None:
    connection.execute(
        text(
            "INSERT INTO journal_entries (description, source_type, source_ref, actor_type) "
            "VALUES ('settlement', 'rto_settlement', 'end:x', 'system')"
        )
    )
