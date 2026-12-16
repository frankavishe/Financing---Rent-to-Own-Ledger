"""Pure Chama rules (phase 007): quorum bounds, request outcome, expiry, available balance,
one-time codes and payout destinations."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.domain import chama as rules
from app.domain.chama import ChamaRuleError, Outcome, RequestStatus

NOW = datetime(2027, 1, 10, 9, 0, tzinfo=UTC)
SECRET = "unit-test-otp-secret-0123"


# ---- quorum --------------------------------------------------------------------------------


@pytest.mark.parametrize(("quorum", "admins"), [(2, 3), (3, 4), (2, 4), (4, 5)])
def test_quorum_within_bounds(quorum, admins):
    rules.validate_quorum(quorum, admins)


@pytest.mark.parametrize(("quorum", "admins"), [(2, 2), (1, 3), (3, 3), (0, 5), (5, 5), (2, 1)])
def test_quorum_out_of_bounds(quorum, admins):
    with pytest.raises(ChamaRuleError, match="Quorum must be at least 2"):
        rules.validate_quorum(quorum, admins)


# ---- request outcome -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("quorum", "eligible", "approvals", "rejections", "expected"),
    [
        (2, 2, 0, 0, Outcome.PENDING),
        (2, 2, 1, 0, Outcome.PENDING),
        (2, 2, 2, 0, Outcome.EXECUTE),
        # 2-of-3: the requester can't decide, so one rejection leaves only one possible approval.
        (2, 2, 0, 1, Outcome.REJECT),
        (2, 2, 1, 1, Outcome.REJECT),
        # 2-of-4: three eligible; the first rejection keeps it alive, the second ends it.
        (2, 3, 0, 1, Outcome.PENDING),
        (2, 3, 1, 1, Outcome.PENDING),
        (2, 3, 0, 2, Outcome.REJECT),
        (2, 3, 2, 1, Outcome.EXECUTE),
        # approvals at quorum take priority over an unreachable count
        (2, 2, 2, 1, Outcome.EXECUTE),
        (3, 4, 3, 0, Outcome.EXECUTE),
        (3, 4, 2, 1, Outcome.PENDING),
        (3, 4, 2, 2, Outcome.REJECT),
        # eligible dropped below quorum (an admin was removed)
        (2, 1, 0, 0, Outcome.REJECT),
    ],
)
def test_request_outcome(quorum, eligible, approvals, rejections, expected):
    assert rules.request_outcome(quorum, eligible, approvals, rejections) is expected


# ---- expiry --------------------------------------------------------------------------------


def test_pending_request_expires_at_its_deadline():
    expires = NOW + rules.REQUEST_TTL
    assert rules.effective_status("pending", expires, NOW) is RequestStatus.PENDING
    assert rules.effective_status("pending", expires, expires - timedelta(seconds=1)) is (
        RequestStatus.PENDING
    )
    assert rules.effective_status("pending", expires, expires) is RequestStatus.EXPIRED
    assert rules.effective_status("pending", expires, expires + timedelta(days=1)) is (
        RequestStatus.EXPIRED
    )


@pytest.mark.parametrize("status", ["executed", "rejected", "expired", "cancelled"])
def test_terminal_statuses_never_change(status):
    past = NOW - timedelta(days=30)
    assert rules.effective_status(status, past, NOW) is RequestStatus(status)


# ---- available balance ---------------------------------------------------------------------


def test_available_subtracts_live_pending_requests():
    later = NOW + timedelta(days=3)
    assert rules.available_balance(10_000_000, [(8_000_000, later)], NOW) == 2_000_000
    assert rules.available_balance(10_000_000, [(3, later), (4, later)], NOW) == 9_999_993


def test_available_ignores_overdue_requests():
    overdue = NOW - timedelta(seconds=1)
    assert rules.available_balance(10_000_000, [(8_000_000, overdue)], NOW) == 10_000_000


def test_available_is_never_negative():
    later = NOW + timedelta(days=1)
    assert rules.available_balance(1_000, [(5_000, later)], NOW) == 0
    assert rules.available_balance(0, [], NOW) == 0


# ---- one-time codes ------------------------------------------------------------------------


def test_generate_code_is_always_six_digits():
    for _ in range(500):
        code = rules.generate_code()
        assert len(code) == 6
        assert code.isdigit()


def test_code_check_is_bound_to_request_and_admin():
    request_id, admin_id = uuid.uuid4(), uuid.uuid4()
    stored = rules.hash_code(SECRET, request_id, admin_id, "483920")
    assert len(stored) == 64
    assert "483920" not in stored
    assert rules.check_code(SECRET, request_id, admin_id, "483920", stored)
    assert not rules.check_code(SECRET, request_id, admin_id, "483921", stored)
    assert not rules.check_code(SECRET, uuid.uuid4(), admin_id, "483920", stored)
    assert not rules.check_code(SECRET, request_id, uuid.uuid4(), "483920", stored)
    assert not rules.check_code("another-secret-value-xyz", request_id, admin_id, "483920", stored)


@pytest.mark.parametrize("code", ["12345", "1234567", "abcdef", "", " 12345", "12 345"])
def test_code_format(code):
    with pytest.raises(ChamaRuleError, match="6 digits"):
        rules.validate_code_format(code)


def test_code_format_accepts_six_digits():
    assert rules.validate_code_format(" 012345 ") == "012345"


# ---- payout destinations -------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["0713000123", "+255713000123", "255713000123", "0613 000 123"])
def test_mobile_money_destination_is_normalized(raw):
    normalized = rules.validate_destination("mobile_money", raw)
    assert normalized.startswith("+255")
    assert len(normalized) == 13


@pytest.mark.parametrize("raw", ["0513000123", "12345", "", "+254713000123"])
def test_mobile_money_destination_refused(raw):
    with pytest.raises(ChamaRuleError):
        rules.validate_destination("mobile_money", raw)


@pytest.mark.parametrize("raw", ["0150123456789", "AB12CD", "NMB 0012 3456 7890", "a" * 34])
def test_bank_destination_accepted(raw):
    normalized = rules.validate_destination("bank_account", raw)
    assert normalized.isalnum()
    assert normalized == normalized.upper()


@pytest.mark.parametrize("raw", ["12345", "a" * 35, "0150-12345!", ""])
def test_bank_destination_refused(raw):
    with pytest.raises(ChamaRuleError):
        rules.validate_destination("bank_account", raw)


def test_unknown_destination_kind_refused():
    with pytest.raises(ChamaRuleError):
        rules.validate_destination("cash", "0713000123")


def test_mask_destination_shows_last_three_characters():
    assert rules.mask_destination("+255713000123") == "•••• 123"
    assert rules.mask_destination("0150123456789") == "•••• 789"
    assert rules.mask_destination("AB12CD") == "•••• 2CD"


# ---- text ----------------------------------------------------------------------------------


def test_text_bounds():
    assert rules.validate_text("  Kibaha Land Group  ", "Name", 3, 120) == "Kibaha Land Group"
    with pytest.raises(ChamaRuleError, match="Name must be 3-120 characters"):
        rules.validate_text("ab", "Name", 3, 120)
    with pytest.raises(ChamaRuleError, match="Purpose must be 3-500 characters"):
        rules.validate_text("x" * 501, "Purpose", 3, 500)


def test_account_codes():
    chama_id = uuid.UUID("12345678-1234-5678-1234-567812345678")
    assert rules.pool_account_code(chama_id) == "2500-123456781234"
    assert rules.payable_account_code(chama_id) == "2400-123456781234"
