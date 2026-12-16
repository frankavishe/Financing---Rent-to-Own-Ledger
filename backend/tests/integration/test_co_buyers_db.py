"""DB-level co-buying guarantees (migration 0006), exercised with raw SQL that bypasses the app."""

import uuid

import pytest
from alembic import command
from sqlalchemy import Connection, text

from tests.conftest import scratch_database
from tests.integration.test_late_rules_db import _ending
from tests.integration.test_rto_db import (  # noqa: F401 - parties is a fixture
    _account,
    _agreement,
    _entry,
    _event,
    _raises,
    _split,
    _user,
    parties,
)

pytestmark = pytest.mark.usefixtures("connection")


def _member(conn: Connection, agreement, user, *, lead: bool = False) -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO rto_co_buyers (agreement_id, user_id, is_lead, added_by_type) "
            "VALUES (:a, :u, :lead, 'operator') RETURNING id"
        ),
        {"a": agreement, "u": user, "lead": lead},
    ).scalar_one()


# ---- memberships ---------------------------------------------------------------------------


def test_one_live_membership_per_person(connection: Connection, parties) -> None:  # noqa: F811
    a = _agreement(connection, parties)
    b = _agreement(connection, parties, t=parties["tenant2"])
    _member(connection, a, parties["tenant"], lead=True)
    _raises(
        connection,
        "INSERT INTO rto_co_buyers (agreement_id, user_id, added_by_type) "
        "VALUES (:a, :u, 'operator')",
        "uq_rto_co_buyers_live_user",
        {"a": b, "u": parties["tenant"]},
    )


def test_one_lead_per_agreement(connection: Connection, parties) -> None:  # noqa: F811
    a = _agreement(connection, parties)
    _member(connection, a, parties["tenant"], lead=True)
    _raises(
        connection,
        "INSERT INTO rto_co_buyers (agreement_id, user_id, is_lead, added_by_type) "
        "VALUES (:a, :u, true, 'operator')",
        "uq_rto_co_buyers_lead",
        {"a": a, "u": parties["tenant2"]},
    )


def test_memberships_cannot_be_deleted_or_rewritten(
    connection: Connection,
    parties,  # noqa: F811
) -> None:
    a = _agreement(connection, parties)
    _member(connection, a, parties["tenant"], lead=True)
    m = _member(connection, a, parties["tenant2"])
    _raises(connection, "DELETE FROM rto_co_buyers", "cannot be deleted")
    _raises(connection, "TRUNCATE rto_co_buyers", "is append-only")
    _raises(
        connection,
        "UPDATE rto_co_buyers SET user_id = :u WHERE id = :m",
        "only the leave columns",
        {"u": parties["landlord"], "m": m},
    )
    _raises(
        connection,
        "UPDATE rto_co_buyers SET is_lead = true WHERE id = :m",
        "only the leave columns",
        {"m": m},
    )


def test_leave_columns_are_set_once(connection: Connection, parties) -> None:  # noqa: F811
    a = _agreement(connection, parties)
    lead = _member(connection, a, parties["tenant"], lead=True)
    m = _member(connection, a, parties["tenant2"])
    connection.execute(
        text(
            "UPDATE rto_co_buyers SET left_at = now(), left_reason = 'removed', "
            "removed_by_type = 'operator', remove_reason = 'Added by mistake' WHERE id = :m"
        ),
        {"m": m},
    )
    _raises(
        connection,
        "UPDATE rto_co_buyers SET left_at = now() WHERE id = :m",
        "already ended",
        {"m": m},
    )
    # A removed person may join again, as a new row.
    _member(connection, a, parties["tenant2"])
    # The lead cannot be removed; a removal needs its reason; an ending carries none.
    _raises(
        connection,
        "UPDATE rto_co_buyers SET left_at = now(), left_reason = 'removed', "
        "removed_by_type = 'operator', remove_reason = 'nope' WHERE id = :m",
        "ck_rto_co_buyers_lead_stays",
        {"m": lead},
    )
    _raises(
        connection,
        "UPDATE rto_co_buyers SET left_at = now(), left_reason = 'ended', "
        "remove_reason = 'nope' WHERE id = :m",
        "ck_rto_co_buyers_removed",
        {"m": lead},
    )
    _raises(
        connection,
        "UPDATE rto_co_buyers SET left_at = now() WHERE id = :m",
        "ck_rto_co_buyers_left",
        {"m": lead},
    )
    _raises(
        connection,
        "UPDATE rto_co_buyers SET left_at = now(), left_reason = 'paused' WHERE id = :m",
        "ck_rto_co_buyers_left_reason",
        {"m": lead},
    )


# ---- splits and returns --------------------------------------------------------------------


def test_split_payer_is_required(connection: Connection, parties) -> None:  # noqa: F811
    a = _agreement(connection, parties)
    _split(connection, a, "payment", _event(connection))  # with a payer: fine
    _raises(
        connection,
        "INSERT INTO rto_splits (agreement_id, kind, payment_event_id, source_amount, "
        "journal_entry_id, actor_type) VALUES (:a, 'payment', :ev, 5, :e, 'system')",
        "payer_user_id",
        {"a": a, "ev": _event(connection), "e": _entry(connection)},
    )


def test_ending_returns_are_append_only(connection: Connection, parties) -> None:  # noqa: F811
    a = _agreement(connection, parties, active=False)
    ending = _ending(connection, a)
    _raises(
        connection,
        "INSERT INTO rto_ending_returns (ending_id, user_id, amount) VALUES (:e, :u, 0)",
        "ck_rto_ending_returns_amount",
        {"e": ending, "u": parties["tenant"]},
    )
    connection.execute(
        text("INSERT INTO rto_ending_returns (ending_id, user_id, amount) VALUES (:e, :u, 5)"),
        {"e": ending, "u": parties["tenant"]},
    )
    _raises(
        connection,
        "INSERT INTO rto_ending_returns (ending_id, user_id, amount) VALUES (:e, :u, 5)",
        "uq_rto_ending_returns_user",
        {"e": ending, "u": parties["tenant"]},
    )
    for sql in (
        "UPDATE rto_ending_returns SET amount = 6",
        "DELETE FROM rto_ending_returns",
        "TRUNCATE rto_ending_returns",
    ):
        _raises(connection, sql, "is append-only")


# ---- backfill ------------------------------------------------------------------------------


def test_backfill_from_0005() -> None:
    """Agreements made before 0006 get their tenant as lead, payer and ending return."""
    with scratch_database("0005_late_rules") as (engine, cfg):
        with engine.begin() as conn:
            p = {
                "tenant": _user(conn, "+255712000001", "tenant"),
                "tenant2": _user(conn, "+255712000002", "tenant"),
                "landlord": _user(conn, "+255754000001", "landlord"),
                "rent": _account(conn, "2300-RAW"),
            }
            live = _agreement(conn, p)
            ended = _agreement(conn, p, t=p["tenant2"], active=False)
            conn.execute(
                text(
                    "INSERT INTO rto_splits (agreement_id, kind, payment_event_id, "
                    "source_amount, journal_entry_id, actor_type) "
                    "VALUES (:a, 'payment', :ev, 5, :e, 'system')"
                ),
                {"a": live, "ev": _event(conn), "e": _entry(conn)},
            )
            _ending(conn, ended)  # to_tenant 1,370,000
            _agreement(conn, p, t=_user(conn, "+255712000003", "tenant"))  # no splits

        command.upgrade(cfg, "head")

        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT a.id, m.user_id = a.tenant_user_id, m.is_lead, m.left_reason, "
                    "m.joined_at = a.created_at FROM rto_co_buyers m "
                    "JOIN rto_agreements a ON a.id = m.agreement_id"
                )
            ).all()
            assert len(rows) == 3
            by_agreement = {r[0]: r[1:] for r in rows}
            assert by_agreement[live] == (True, True, None, True)
            assert by_agreement[ended] == (True, True, "ended", True)
            payer_ok = conn.execute(
                text(
                    "SELECT bool_and(s.payer_user_id = a.tenant_user_id) FROM rto_splits s "
                    "JOIN rto_agreements a ON a.id = s.agreement_id"
                )
            ).scalar_one()
            assert payer_ok is True
            returns = conn.execute(text("SELECT user_id, amount FROM rto_ending_returns")).all()
            assert returns == [(p["tenant2"], 1_370_000)]

        command.downgrade(cfg, "0005_late_rules")  # and the downgrade works with data in place
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT to_regclass('rto_co_buyers') IS NULL")).scalar_one()
                is True
            )
