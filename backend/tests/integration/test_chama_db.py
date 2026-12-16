"""DB-level Chama guarantees (migration 0007), exercised with raw SQL that bypasses the app."""

import uuid

import pytest
from alembic import command
from sqlalchemy import Connection, text

from tests.conftest import scratch_database
from tests.integration.test_rto_db import _account, _entry, _event, _raises, _user

pytestmark = pytest.mark.usefixtures("connection")


@pytest.fixture
def raw(connection: Connection) -> dict:
    admins = [_user(connection, f"+25575600090{i}", "chama_admin") for i in range(3)]
    member = _user(connection, "+255713000901", "chama_member")
    chama = _chama(connection, admins[0])
    return {"admins": admins, "member": member, "chama": chama}


def _chama(conn: Connection, creator, name: str = "Raw Chama") -> uuid.UUID:
    pool = _account(conn, f"2500-{uuid.uuid4().hex[:12]}")
    return conn.execute(
        text(
            "INSERT INTO chamas (name, quorum, pool_account_id, created_by_type, created_by_id) "
            "VALUES (:n, 2, :p, 'user', :u) RETURNING id"
        ),
        {"n": name, "p": pool, "u": creator},
    ).scalar_one()


def _person(conn: Connection, table: str, chama, user) -> uuid.UUID:
    return conn.execute(
        text(
            f"INSERT INTO {table} (chama_id, user_id, added_by_type) "  # noqa: S608 - test
            "VALUES (:c, :u, 'operator') RETURNING id"
        ),
        {"c": chama, "u": user},
    ).scalar_one()


def _payee(conn: Connection, *, verified: bool = False) -> uuid.UUID:
    payee = conn.execute(
        text(
            "INSERT INTO payees (name, kind, destination_kind, destination, destination_masked,"
            " created_by_type) VALUES ('Raw Payee', 'surveyor', 'mobile_money',"
            " '+255713000123', '•••• 123', 'operator') RETURNING id"
        )
    ).scalar_one()
    if verified:
        conn.execute(
            text(
                "UPDATE payees SET verified_at = now(), verified_by_type = 'operator',"
                " payable_account_id = :a WHERE id = :p"
            ),
            {"a": _account(conn, f"2400-{uuid.uuid4().hex[:12]}"), "p": payee},
        )
    return payee


def _request(conn: Connection, chama, payee, requester) -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO chama_disbursement_requests (chama_id, payee_id, amount, purpose,"
            " requested_by_id, created_at, expires_at) VALUES (:c, :p, 100, 'Survey fee',"
            " :u, now(), now() + interval '7 days') RETURNING id"
        ),
        {"c": chama, "p": payee, "u": requester},
    ).scalar_one()


def _decision(conn: Connection, request, admin, decision: str = "approve") -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO chama_decisions (request_id, admin_user_id, decision, reason)"
            " VALUES (:r, :a, :d, :reason) RETURNING id"
        ),
        {
            "r": request,
            "a": admin,
            "d": decision,
            "reason": None if decision == "approve" else "Wrong invoice",
        },
    ).scalar_one()


def _otp(conn: Connection, request, admin) -> uuid.UUID:
    return conn.execute(
        text(
            "INSERT INTO chama_otps (request_id, admin_user_id, code_hmac, issued_at, expires_at)"
            " VALUES (:r, :a, repeat('a', 64), now(), now() + interval '5 minutes') RETURNING id"
        ),
        {"r": request, "a": admin},
    ).scalar_one()


def _control(conn: Connection, user, account, chama=None) -> uuid.UUID:
    number = f"{uuid.uuid4().int % 10**12:012d}"
    return conn.execute(
        text(
            "INSERT INTO control_numbers (number, tenant_user_id, receipts_account_id, chama_id)"
            " VALUES (:n, :u, :a, :c) RETURNING id"
        ),
        {"n": number, "u": user, "a": account, "c": chama},
    ).scalar_one()


# ---- chamas --------------------------------------------------------------------------------


def test_chama_quorum_at_least_two(connection: Connection, raw) -> None:
    _raises(
        connection,
        "UPDATE chamas SET quorum = 1 WHERE id = :c",
        "ck_chamas_quorum",
        {"c": raw["chama"]},
    )


def test_chama_only_quorum_changes(connection: Connection, raw) -> None:
    connection.execute(text("UPDATE chamas SET quorum = 3 WHERE id = :c"), {"c": raw["chama"]})
    _raises(
        connection,
        "UPDATE chamas SET name = 'Other' WHERE id = :c",
        "only the quorum may change",
        {"c": raw["chama"]},
    )
    _raises(connection, "DELETE FROM chamas", "cannot be deleted")
    _raises(connection, "TRUNCATE chamas CASCADE", "is append-only")


def test_chama_name_unique_case_insensitive(connection: Connection, raw) -> None:
    pool = _account(connection, f"2500-{uuid.uuid4().hex[:12]}")
    _raises(
        connection,
        "INSERT INTO chamas (name, quorum, pool_account_id, created_by_type)"
        " VALUES ('RAW CHAMA', 2, :p, 'operator')",
        "uq_chamas_name",
        {"p": pool},
    )


# ---- admins and members --------------------------------------------------------------------


@pytest.mark.parametrize("table", ["chama_admins", "chama_members"])
def test_one_live_row_per_person(connection: Connection, raw, table: str) -> None:
    _person(connection, table, raw["chama"], raw["admins"][0])
    _raises(
        connection,
        f"INSERT INTO {table} (chama_id, user_id, added_by_type) "  # noqa: S608
        "VALUES (:c, :u, 'operator')",
        f"uq_{table}_live",
        {"c": raw["chama"], "u": raw["admins"][0]},
    )


@pytest.mark.parametrize("table", ["chama_admins", "chama_members"])
def test_people_removed_once_never_deleted(connection: Connection, raw, table: str) -> None:
    row = _person(connection, table, raw["chama"], raw["admins"][1])
    _raises(connection, f"DELETE FROM {table}", "cannot be deleted")  # noqa: S608
    _raises(
        connection,
        f"UPDATE {table} SET user_id = :u WHERE id = :r",  # noqa: S608
        "only the removal columns",
        {"u": raw["member"], "r": row},
    )
    connection.execute(
        text(
            f"UPDATE {table} SET removed_at = now(), removed_by_type = 'operator'"  # noqa: S608
            " WHERE id = :r"
        ),
        {"r": row},
    )
    _raises(
        connection,
        f"UPDATE {table} SET removed_at = now() WHERE id = :r",  # noqa: S608
        "already removed",
        {"r": row},
    )
    # a removed person can be added again
    _person(connection, table, raw["chama"], raw["admins"][1])


# ---- payees --------------------------------------------------------------------------------


def test_payee_destination_never_changes(connection: Connection, raw) -> None:
    payee = _payee(connection)
    _raises(
        connection,
        "UPDATE payees SET destination = '+255713999999' WHERE id = :p",
        "never change",
        {"p": payee},
    )
    _raises(connection, "DELETE FROM payees", "cannot be deleted")


def test_payee_revoked_only_after_verified(connection: Connection, raw) -> None:
    payee = _payee(connection)
    _raises(
        connection,
        "UPDATE payees SET revoked_at = now(), revoked_by_type = 'operator',"
        " revoke_reason = 'Fraud' WHERE id = :p",
        "ck_payees_revoked_after|only a verified payee",
        {"p": payee},
    )


def test_payee_verification_and_revocation_set_once(connection: Connection, raw) -> None:
    payee = _payee(connection, verified=True)
    _raises(
        connection,
        "UPDATE payees SET verified_at = now() - interval '1 day' WHERE id = :p",
        "verification is set once",
        {"p": payee},
    )
    connection.execute(
        text(
            "UPDATE payees SET revoked_at = now(), revoked_by_type = 'operator',"
            " revoke_reason = 'Closed account' WHERE id = :p"
        ),
        {"p": payee},
    )
    _raises(
        connection,
        "UPDATE payees SET revoke_reason = 'Other' WHERE id = :p",
        "revocation is set once",
        {"p": payee},
    )


# ---- requests ------------------------------------------------------------------------------


def test_executed_request_needs_an_entry(connection: Connection, raw) -> None:
    request = _request(
        connection, raw["chama"], _payee(connection, verified=True), raw["admins"][0]
    )
    _raises(
        connection,
        "UPDATE chama_disbursement_requests SET status = 'executed', closed_at = now(),"
        " close_reason = 'quorum_reached' WHERE id = :r",
        "ck_chama_requests_executed",
        {"r": request},
    )


def test_terminal_request_never_changes(connection: Connection, raw) -> None:
    request = _request(
        connection, raw["chama"], _payee(connection, verified=True), raw["admins"][0]
    )
    connection.execute(
        text(
            "UPDATE chama_disbursement_requests SET status = 'rejected', closed_at = now(),"
            " close_reason = 'quorum_unreachable' WHERE id = :r"
        ),
        {"r": request},
    )
    _raises(
        connection,
        "UPDATE chama_disbursement_requests SET status = 'pending', closed_at = NULL,"
        " close_reason = NULL WHERE id = :r",
        "a closed request never changes",
        {"r": request},
    )
    _raises(connection, "DELETE FROM chama_disbursement_requests", "cannot be deleted")


def test_pending_request_terms_are_immutable(connection: Connection, raw) -> None:
    request = _request(
        connection, raw["chama"], _payee(connection, verified=True), raw["admins"][0]
    )
    _raises(
        connection,
        "UPDATE chama_disbursement_requests SET amount = 1 WHERE id = :r",
        "only the closing columns",
        {"r": request},
    )


def test_request_expiry_is_seven_days(connection: Connection, raw) -> None:
    _raises(
        connection,
        "INSERT INTO chama_disbursement_requests (chama_id, payee_id, amount, purpose,"
        " requested_by_id, created_at, expires_at) VALUES (:c, :p, 100, 'Fee', :u, now(),"
        " now() + interval '30 days')",
        "ck_chama_requests_expiry",
        {"c": raw["chama"], "p": _payee(connection), "u": raw["admins"][0]},
    )


# ---- decisions -----------------------------------------------------------------------------


def test_requester_cannot_decide(connection: Connection, raw) -> None:
    request = _request(
        connection, raw["chama"], _payee(connection, verified=True), raw["admins"][0]
    )
    _raises(
        connection,
        "INSERT INTO chama_decisions (request_id, admin_user_id, decision)"
        " VALUES (:r, :a, 'approve')",
        "requester cannot decide",
        {"r": request, "a": raw["admins"][0]},
    )


def test_one_decision_per_admin_and_append_only(connection: Connection, raw) -> None:
    request = _request(
        connection, raw["chama"], _payee(connection, verified=True), raw["admins"][0]
    )
    _decision(connection, request, raw["admins"][1])
    _raises(
        connection,
        "INSERT INTO chama_decisions (request_id, admin_user_id, decision)"
        " VALUES (:r, :a, 'approve')",
        "uq_chama_decisions_admin",
        {"r": request, "a": raw["admins"][1]},
    )
    _raises(connection, "UPDATE chama_decisions SET decision = 'reject'", "is append-only")
    _raises(connection, "DELETE FROM chama_decisions", "is append-only")


def test_reject_needs_a_reason(connection: Connection, raw) -> None:
    request = _request(
        connection, raw["chama"], _payee(connection, verified=True), raw["admins"][0]
    )
    _raises(
        connection,
        "INSERT INTO chama_decisions (request_id, admin_user_id, decision)"
        " VALUES (:r, :a, 'reject')",
        "ck_chama_decisions_reason",
        {"r": request, "a": raw["admins"][1]},
    )


# ---- deposits ------------------------------------------------------------------------------


def test_deposits_are_append_only(connection: Connection, raw) -> None:
    event = _event(connection)
    entry = connection.execute(
        text("SELECT journal_entry_id FROM payment_events WHERE id = :e"), {"e": event}
    ).scalar_one()
    connection.execute(
        text(
            "INSERT INTO chama_deposits (chama_id, member_user_id, payment_event_id,"
            " journal_entry_id, amount, via) VALUES (:c, :m, :ev, :en, 5, 'receipt')"
        ),
        {"c": raw["chama"], "m": raw["member"], "ev": event, "en": entry},
    )
    _raises(connection, "UPDATE chama_deposits SET amount = 6", "is append-only")
    _raises(connection, "DELETE FROM chama_deposits", "is append-only")
    _raises(
        connection,
        "INSERT INTO chama_deposits (chama_id, member_user_id, payment_event_id,"
        " journal_entry_id, amount, via) VALUES (:c, :m, :ev, :en, 5, 'receipt')",
        "uq_chama_deposits_event",
        {"c": raw["chama"], "m": raw["member"], "ev": event, "en": _entry(connection)},
    )


# ---- one-time codes ------------------------------------------------------------------------


def test_otp_attempts_only_increase(connection: Connection, raw) -> None:
    request = _request(
        connection, raw["chama"], _payee(connection, verified=True), raw["admins"][0]
    )
    otp = _otp(connection, request, raw["admins"][1])
    connection.execute(text("UPDATE chama_otps SET attempts = 2 WHERE id = :o"), {"o": otp})
    _raises(
        connection,
        "UPDATE chama_otps SET attempts = 1 WHERE id = :o",
        "only attempts",
        {"o": otp},
    )
    _raises(
        connection,
        "UPDATE chama_otps SET attempts = 6 WHERE id = :o",
        "ck_chama_otps_attempts",
        {"o": otp},
    )
    _raises(connection, "DELETE FROM chama_otps", "cannot be deleted")


def test_one_live_code_per_admin_and_request(connection: Connection, raw) -> None:
    request = _request(
        connection, raw["chama"], _payee(connection, verified=True), raw["admins"][0]
    )
    otp = _otp(connection, request, raw["admins"][1])
    _raises(
        connection,
        "INSERT INTO chama_otps (request_id, admin_user_id, code_hmac, issued_at, expires_at)"
        " VALUES (:r, :a, repeat('b', 64), now(), now() + interval '5 minutes')",
        "uq_chama_otps_live",
        {"r": request, "a": raw["admins"][1]},
    )
    connection.execute(
        text("UPDATE chama_otps SET superseded_at = now() WHERE id = :o"), {"o": otp}
    )
    _otp(connection, request, raw["admins"][1])  # allowed once the old one is superseded
    _raises(
        connection,
        "UPDATE chama_otps SET superseded_at = NULL WHERE id = :o",
        "only attempts",
        {"o": otp},
    )


# ---- control numbers -----------------------------------------------------------------------


def test_one_active_chama_number_per_member_and_chama(connection: Connection, raw) -> None:
    pool = connection.execute(
        text("SELECT pool_account_id FROM chamas WHERE id = :c"), {"c": raw["chama"]}
    ).scalar_one()
    _control(connection, raw["member"], pool, raw["chama"])
    _raises(
        connection,
        "INSERT INTO control_numbers (number, tenant_user_id, receipts_account_id, chama_id)"
        " VALUES ('123456789012', :u, :a, :c)",
        "uq_control_numbers_active_chama_member",
        {"u": raw["member"], "a": pool, "c": raw["chama"]},
    )


def test_tenant_and_chama_numbers_coexist(connection: Connection, raw) -> None:
    pool = connection.execute(
        text("SELECT pool_account_id FROM chamas WHERE id = :c"), {"c": raw["chama"]}
    ).scalar_one()
    other = _chama(connection, raw["admins"][0], name="Second Chama")
    other_pool = connection.execute(
        text("SELECT pool_account_id FROM chamas WHERE id = :c"), {"c": other}
    ).scalar_one()
    receipts = _account(connection, "2100-RAWMEMBER")
    _control(connection, raw["member"], receipts)
    _control(connection, raw["member"], pool, raw["chama"])
    _control(connection, raw["member"], other_pool, other)
    _raises(
        connection,
        "INSERT INTO control_numbers (number, tenant_user_id, receipts_account_id)"
        " VALUES ('123456789012', :u, :a)",
        "uq_control_numbers_active_tenant",
        {"u": raw["member"], "a": receipts},
    )


def test_control_number_chama_is_immutable(connection: Connection, raw) -> None:
    receipts = _account(connection, "2100-RAWIMMUT")
    control = _control(connection, raw["member"], receipts)
    _raises(
        connection,
        "UPDATE control_numbers SET chama_id = :c WHERE id = :n",
        "only is_active may change",
        {"c": raw["chama"], "n": control},
    )


# ---- migration round trip ------------------------------------------------------------------


def test_upgrade_downgrade_upgrade() -> None:
    with scratch_database("head") as (engine, cfg):
        command.downgrade(cfg, "0006_co_buyers")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('chamas') IS NULL")).scalar_one()
        command.upgrade(cfg, "head")
        with engine.begin() as conn:
            admin = _user(conn, "+255756000999", "chama_admin")
            member = _user(conn, "+255713000999", "chama_member")
            chama = _chama(conn, admin)
            pool = conn.execute(
                text("SELECT pool_account_id FROM chamas WHERE id = :c"), {"c": chama}
            ).scalar_one()
            _control(conn, member, pool, chama)
        with pytest.raises(Exception, match="Chama control numbers"):
            command.downgrade(cfg, "0006_co_buyers")
