"""Pure rent-to-own rules: terms, due dates, lateness, late fees, the split and ownership %.

No database access here. Amounts are whole shillings (int); percentages are Decimal.
"""

import calendar
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import ROUND_DOWN, Decimal, localcontext

from app.domain.ledger import MAX_AMOUNT

# Tanzania has used UTC+3 with no DST since 1961; a fixed offset avoids needing tzdata.
DAR = timezone(timedelta(hours=3), "EAT")

LABEL_MIN, LABEL_MAX = 3, 120
_HUNDRED = Decimal("100.00")
_CENT = Decimal("0.01")


class InvalidTerms(ValueError):  # noqa: N818 - domain name from the spec
    """Agreement terms break a rule. The message is safe to show to users."""


def validate_terms(price: int, rent: int, label: str) -> None:
    for name, value in (("Purchase price", price), ("Monthly rent", rent)):
        if type(value) is not int:
            raise InvalidTerms(f"{name} must be whole shillings")
        if not 0 < value <= MAX_AMOUNT:
            raise InvalidTerms(f"{name} must be between 1 and {MAX_AMOUNT:,} shillings")
    if rent >= price:
        raise InvalidTerms("Rent must be less than the purchase price")
    if not LABEL_MIN <= len(label.strip()) <= LABEL_MAX:
        raise InvalidTerms(f"Property label must be {LABEL_MIN}-{LABEL_MAX} characters")


def dar_date(moment: datetime) -> date:
    """The calendar date in Dar es Salaam at `moment` (which must be timezone-aware)."""
    return moment.astimezone(DAR).date()


def due_date(start: date, year: int, month: int) -> date:
    """Rent for (year, month) falls due on the start day, clamped to the month's last day."""
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def months_due(start: date, as_of: date) -> int:
    """How many monthly rents have fallen due by `as_of` (the first is due on the start date)."""
    if as_of < start:
        return 0
    k = (as_of.year - start.year) * 12 + (as_of.month - start.month)
    return k + 1 if as_of >= due_date(start, as_of.year, as_of.month) else k


def rent_owed(months: int, monthly_rent: int, rent_applied: int) -> int:
    return max(0, months * monthly_rent - rent_applied)


@dataclass(frozen=True, slots=True)
class SplitParts:
    rent: int
    equity: int
    unapplied: int
    fee: int = 0


def split(amount: int, rent_owed: int, equity_room: int, fee_owed: int = 0) -> SplitParts:
    """Fees first, then rent, then equity up to the room left; the rest is unapplied."""
    if amount <= 0:
        raise ValueError("amount must be positive")
    if rent_owed < 0 or equity_room < 0 or fee_owed < 0:
        raise ValueError("fees owed, rent owed and equity room cannot be negative")
    fee = min(amount, fee_owed)
    rent = min(amount - fee, rent_owed)
    equity = min(amount - fee - rent, equity_room)
    return SplitParts(rent=rent, equity=equity, unapplied=amount - fee - rent - equity, fee=fee)


def _floor_pct(part: int, whole: int) -> Decimal:
    """part / whole * 100, rounded DOWN to 0.01 and capped at 100.00; 0.00 when part <= 0."""
    if part <= 0:
        return Decimal("0.00")
    with localcontext() as ctx:
        ctx.prec = 40
        pct = (Decimal(part) * 100 / Decimal(whole)).quantize(_CENT, rounding=ROUND_DOWN)
    return min(pct, _HUNDRED)


def ownership_pct(equity: int, price: int) -> Decimal:
    """equity / price * 100, rounded DOWN to 0.01 and capped at 100.00 (never overstated)."""
    if price <= 0:
        raise ValueError("price must be positive")
    return _floor_pct(equity, price)


# ---- co-buying (phase 006) -----------------------------------------------------------------

MAX_CO_BUYERS = 10


def share_pct(part: int, whole: int) -> Decimal:
    """A co-buyer's share of the equity: rounded down to 0.01; 0.00 when nothing is in (R4)."""
    if whole <= 0:
        return Decimal("0.00")
    return _floor_pct(part, whole)


def largest_remainder(total: int, weights: list[int], order: list[int]) -> list[int]:
    """Split `total` shillings in proportion to `weights`, exactly (research R5).

    Each part is total * w // sum(w); the leftover shillings go one each to the largest
    fractional remainders, ties to the lowest `order`. Zero weights get 0. When every weight is
    0, everything goes to the lowest `order` (the lead). Negative input raises ValueError.
    """
    if total < 0 or any(w < 0 for w in weights):
        raise ValueError("total and weights cannot be negative")
    if len(weights) != len(order):
        raise ValueError("weights and order must have the same length")
    if not weights:
        if total:
            raise ValueError("nobody to give the total to")
        return []
    whole = sum(weights)
    if whole == 0:
        parts = [0] * len(weights)
        parts[min(range(len(weights)), key=lambda i: order[i])] = total
        return parts
    parts = [total * w // whole for w in weights]
    left = total - sum(parts)
    by_remainder = sorted(
        (i for i in range(len(weights)) if weights[i] > 0),
        key=lambda i: (-(total * weights[i] % whole), order[i]),
    )
    for i in by_remainder[:left]:
        parts[i] += 1
    return parts


# ---- missed-payment rules (phase 005) ------------------------------------------------------

DEFAULT_GRACE_DAYS = 7
DEFAULT_FEE_BPS = 500
DEFAULT_AFTER_MONTHS = 3
GRACE_MAX = 28
FEE_BPS_MAX = 2500
DEFAULT_AFTER_MIN, DEFAULT_AFTER_MAX = 1, 12
REASON_MIN, REASON_MAX = 3, 500

STATUSES = ("current", "late", "in_default", "converted", "forfeited")
OUTCOMES = ("converted", "forfeited")

_PCT = re.compile(r"^(\d{1,2})(?:\.(\d{1,2}))?$")


def parse_fee_pct(raw: str) -> int:
    """'5', '5.0' or '5.00' -> 500 basis points. At most 2 decimals, 0.00-25.00."""
    match = _PCT.match(raw.strip()) if isinstance(raw, str) else None
    if match is None:
        raise InvalidTerms("Late fee must be a percentage with at most 2 decimals, e.g. 5.00")
    bps = int(match.group(1)) * 100 + int((match.group(2) or "0").ljust(2, "0"))
    if bps > FEE_BPS_MAX:
        raise InvalidTerms("Late fee must be between 0.00% and 25.00%")
    return bps


def format_fee_pct(bps: int) -> str:
    return f"{bps // 100}.{bps % 100:02d}"


def validate_late_terms(grace_days: int, fee_bps: int, default_after_months: int) -> None:
    for value in (grace_days, fee_bps, default_after_months):
        if type(value) is not int:
            raise InvalidTerms("Late terms must be whole numbers")
    if not 0 <= grace_days <= GRACE_MAX:
        raise InvalidTerms(f"Grace period must be between 0 and {GRACE_MAX} days")
    if not 0 <= fee_bps <= FEE_BPS_MAX:
        raise InvalidTerms("Late fee must be between 0.00% and 25.00%")
    if not DEFAULT_AFTER_MIN <= default_after_months <= DEFAULT_AFTER_MAX:
        raise InvalidTerms(
            f"Default threshold must be between {DEFAULT_AFTER_MIN} and {DEFAULT_AFTER_MAX}"
            " late months"
        )


def month_due_date(start: date, k: int) -> date:
    """Due date of month k (1-based) of an agreement that started on `start`."""
    if k < 1:
        raise ValueError("month index starts at 1")
    months = start.month - 1 + (k - 1)
    return due_date(start, start.year + months // 12, months % 12 + 1)


def grace_deadline(due: date, grace_days: int) -> date:
    """The last day (Dar calendar) on which month rent can be paid without being late."""
    return due + timedelta(days=grace_days)


def deadline_cutoff(deadline: date) -> datetime:
    """The UTC instant at which the grace deadline has passed: midnight Dar after it."""
    return datetime.combine(deadline + timedelta(days=1), time(0), tzinfo=DAR).astimezone(UTC)


def month_unpaid(k: int, rent: int, rent_applied: int) -> int:
    """Rent still unpaid for month k when months are covered oldest first."""
    return max(0, min(rent, k * rent - rent_applied))


def late_month_indices(
    start: date, rent: int, grace_days: int, rent_applied: int, today: date
) -> list[int]:
    """Months whose grace deadline has passed by `today` and which are not fully covered."""
    first_uncovered = rent_applied // rent + 1
    late = []
    for k in range(first_uncovered, months_due(start, today) + 1):
        if today > grace_deadline(month_due_date(start, k), grace_days):
            late.append(k)
    return late


def days_late(start: date, grace_days: int, late: list[int], today: date) -> int:
    if not late:
        return 0
    return (today - grace_deadline(month_due_date(start, min(late)), grace_days)).days


def status(late_months: int, default_after_months: int, outcome: str | None = None) -> str:
    if outcome is not None:
        return outcome
    if late_months >= default_after_months:
        return "in_default"
    return "late" if late_months else "current"


def next_due(
    start: date, rent: int, grace_days: int, rent_applied: int, today: date
) -> tuple[date, date]:
    """(due date, grace deadline) of the oldest uncovered month that can still be paid on time.

    Months whose grace deadline passed before `today` are late (their fee is due), so they are
    skipped: the deadline returned is never in the past.
    """
    k = rent_applied // rent + 1
    while today > grace_deadline(month_due_date(start, k), grace_days):
        k += 1
    due = month_due_date(start, k)
    return due, grace_deadline(due, grace_days)


def overdue_rent(late: list[int], rent: int, rent_applied: int) -> int:
    """Rent still unpaid for the late months (those past their grace deadline)."""
    return sum(month_unpaid(k, rent, rent_applied) for k in late)


def late_fee(unpaid: int, bps: int) -> int:
    """bps of the unpaid rent, rounded down to whole shillings."""
    if unpaid < 0 or bps < 0:
        raise ValueError("unpaid and bps cannot be negative")
    return unpaid * bps // 10_000


def fee_candidates(
    start: date,
    grace_days: int,
    fees_from: date,
    today: date,
    charged: set[int],
    covered_months: int = 0,
) -> list[int]:
    """Months that may owe a fee: deadline passed, on/after fees_from and not yet charged.

    `covered_months` lets callers skip months that were already fully covered (they could
    still have been late at their cutoff, so pass 0 unless that is known to be impossible).
    """
    out = []
    for k in range(covered_months + 1, months_due(start, today) + 1):
        deadline = grace_deadline(month_due_date(start, k), grace_days)
        if today > deadline and deadline >= fees_from and k not in charged:
            out.append(k)
    return out


def validate_reason(reason: str) -> str:
    reason = reason.strip()
    if not REASON_MIN <= len(reason) <= REASON_MAX:
        raise InvalidTerms(f"Reason must be {REASON_MIN}-{REASON_MAX} characters")
    return reason
