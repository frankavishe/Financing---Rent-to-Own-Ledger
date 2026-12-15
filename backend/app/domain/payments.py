"""Pure payments-intake rules: control numbers, payer masking, the provider-neutral payment.

No database or provider specifics here. Provider payloads are translated into
`InboundPayment` by an adapter (app/adapters/payments), never past it (constitution VI).
"""

import re
import secrets
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from app.domain.phone import normalize_tz_phone

CONTROL_NUMBER_LENGTH = 12
CONTROL_NUMBER_PREFIX = "9"
_SEPARATORS = re.compile(r"[\s\-]")
_DIGITS = re.compile(r"^[0-9]+$")


class Outcome(StrEnum):
    MATCHED = "matched"
    SUSPENSE = "suspense"
    REJECTED = "rejected"


class PaymentStatus(StrEnum):
    """Displayed status: the stored outcome, or `allocated` once a suspense allocation exists."""

    MATCHED = "matched"
    SUSPENSE = "suspense"
    ALLOCATED = "allocated"
    REJECTED = "rejected"


# ---- control numbers -----------------------------------------------------------------------


def luhn_check_digit(payload: str) -> str:
    """The Luhn digit that makes `payload + digit` valid."""
    if not _DIGITS.match(payload):
        raise ValueError("payload must be digits")
    total = 0
    # Walk right-to-left; the digit next to the (future) check digit is doubled.
    for i, ch in enumerate(reversed(payload)):
        d = int(ch)
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return str((10 - total % 10) % 10)


def luhn_valid(number: str) -> bool:
    if len(number) < 2 or not _DIGITS.match(number):
        return False
    return luhn_check_digit(number[:-1]) == number[-1]


def generate_control_number() -> str:
    body = CONTROL_NUMBER_PREFIX + "".join(
        str(secrets.randbelow(10)) for _ in range(CONTROL_NUMBER_LENGTH - 2)
    )
    return body + luhn_check_digit(body)


def normalize_control_number(raw: str | None) -> str:
    """Strip whitespace and dashes payers commonly type; does not validate."""
    return _SEPARATORS.sub("", raw or "")


def is_valid_control_number(number: str) -> bool:
    return len(number) == CONTROL_NUMBER_LENGTH and luhn_valid(number)


# ---- payer privacy -------------------------------------------------------------------------


def mask_msisdn(raw: str | None) -> str:
    """`+255 7•• ••• 123` (first national digit and last three) or `unknown`.

    The raw number is personal data (constitution VII): it must not be stored or logged.
    """
    try:
        e164 = normalize_tz_phone(raw or "")
    except ValueError:
        return "unknown"
    national = e164[4:]
    return f"+255 {national[0]}•• ••• {national[-3:]}"


# ---- provider-neutral payment --------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class InboundPayment:
    provider: str
    provider_txn_id: str
    control_number_raw: str
    amount: int
    currency: str
    payer_masked: str
    paid_at: datetime | None


class InvalidPayment(ValueError):
    """A verified notification whose content cannot be accepted.

    `provider_txn_id` is None when the notification cannot even be identified.
    """

    def __init__(self, reason: str, provider_txn_id: str | None = None, **fields):
        super().__init__(reason)
        self.reason = reason
        self.provider_txn_id = provider_txn_id
        # Best-effort extras for recording a rejected event (all already safe/masked).
        self.fields = fields
