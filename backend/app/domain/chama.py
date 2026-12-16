"""Pure Chama rules (phase 007). No database access and no settings: secrets are passed in.

- Quorum: 2 <= M <= admins - 1, because the requester can never approve their own request (R5).
- A request executes when approvals reach the quorum, and is rejected as soon as the admins
  who have not rejected it can no longer reach the quorum (R9).
- A pending request is expired once `now >= expires_at`. Views compute this; writes persist it
  (R8).
- One-time codes are stored only as HMAC-SHA256(secret, request|admin|code) (R7).
"""

import hashlib
import hmac
import re
import secrets
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta
from enum import StrEnum

from app.domain.phone import normalize_tz_phone

MIN_QUORUM = 2
REQUEST_TTL = timedelta(days=7)
OTP_TTL = timedelta(minutes=5)
OTP_MAX_ATTEMPTS = 5
CODE_DIGITS = 6
POOL_PREFIX = "2500-"
PAYABLE_PREFIX = "2400-"

PAYEE_KINDS = ("land_seller", "surveyor")
DESTINATION_KINDS = ("mobile_money", "bank_account")

QUORUM_MESSAGE = "Quorum must be at least 2 and at most the number of admins minus 1"

_BANK = re.compile(r"^[A-Z0-9]{6,34}$")
_CODE = re.compile(r"^[0-9]{6}$")


class ChamaRuleError(ValueError):
    """A Chama rule was broken. The message is safe to show to users (never echoes input)."""


class Outcome(StrEnum):
    PENDING = "pending"
    EXECUTE = "execute"
    REJECT = "reject"


class RequestStatus(StrEnum):
    PENDING = "pending"
    EXECUTED = "executed"
    REJECTED = "rejected"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class CloseReason(StrEnum):
    QUORUM_REACHED = "quorum_reached"
    QUORUM_UNREACHABLE = "quorum_unreachable"
    EXPIRED = "expired"
    REQUESTER_CANCELLED = "requester_cancelled"
    ADMIN_REMOVED = "admin_removed"
    PAYEE_REVOKED = "payee_revoked"


# ---- setup ---------------------------------------------------------------------------------


def validate_quorum(quorum: int, admin_count: int) -> None:
    if not MIN_QUORUM <= quorum <= admin_count - 1:
        raise ChamaRuleError(QUORUM_MESSAGE)


def validate_text(value: str, label: str, low: int, high: int) -> str:
    value = (value or "").strip()
    if not low <= len(value) <= high:
        raise ChamaRuleError(f"{label} must be {low}-{high} characters")
    return value


def pool_account_code(chama_id: uuid.UUID) -> str:
    return f"{POOL_PREFIX}{chama_id.hex[:12]}"


def payable_account_code(payee_id: uuid.UUID) -> str:
    return f"{PAYABLE_PREFIX}{payee_id.hex[:12]}"


# ---- requests ------------------------------------------------------------------------------


def request_outcome(quorum: int, eligible: int, approvals: int, rejections: int) -> Outcome:
    """`eligible` = live admins other than the requester; counts are of live eligible admins."""
    if approvals >= quorum:
        return Outcome.EXECUTE
    if eligible - rejections < quorum:
        return Outcome.REJECT
    return Outcome.PENDING


def effective_status(status: str, expires_at: datetime, now: datetime) -> RequestStatus:
    current = RequestStatus(status)
    if current is RequestStatus.PENDING and now >= expires_at:
        return RequestStatus.EXPIRED
    return current


def available_balance(
    pool_balance: int, pending: Iterable[tuple[int, datetime]], now: datetime
) -> int:
    """Pool minus the amounts of pending requests that have not passed their deadline."""
    reserved = sum(amount for amount, expires_at in pending if now < expires_at)
    return max(0, pool_balance - reserved)


# ---- one-time codes ------------------------------------------------------------------------


def generate_code() -> str:
    return f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"


def hash_code(secret: str, request_id: uuid.UUID, admin_id: uuid.UUID, code: str) -> str:
    message = f"{request_id}|{admin_id}|{code}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def check_code(
    secret: str, request_id: uuid.UUID, admin_id: uuid.UUID, code: str, stored: str
) -> bool:
    return hmac.compare_digest(hash_code(secret, request_id, admin_id, code), stored)


def validate_code_format(code: str) -> str:
    code = (code or "").strip()
    if not _CODE.fullmatch(code):
        raise ChamaRuleError("The code must be 6 digits")
    return code


# ---- payees --------------------------------------------------------------------------------


def validate_destination(kind: str, raw: str) -> str:
    if kind == "mobile_money":
        try:
            return normalize_tz_phone(raw)
        except ValueError:
            raise ChamaRuleError(
                "Enter a valid Tanzanian mobile money number, e.g. 0712 345 678"
            ) from None
    if kind == "bank_account":
        compact = re.sub(r"\s+", "", raw or "").upper()
        if not _BANK.fullmatch(compact):
            raise ChamaRuleError("A bank account number must be 6-34 letters or digits")
        return compact
    raise ChamaRuleError("Destination kind must be mobile_money or bank_account")


def mask_destination(destination: str) -> str:
    return f"•••• {destination[-3:]}"
