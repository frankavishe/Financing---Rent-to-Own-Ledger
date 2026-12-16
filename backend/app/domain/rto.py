"""Pure rent-to-own rules: terms, due dates, the rent-first split and ownership percentage.

No database access here. Amounts are whole shillings (int); percentages are Decimal.
"""

import calendar
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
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


def split(amount: int, rent_owed: int, equity_room: int) -> SplitParts:
    """Rent first, then equity up to the room left before the price; the rest is unapplied."""
    if amount <= 0:
        raise ValueError("amount must be positive")
    if rent_owed < 0 or equity_room < 0:
        raise ValueError("rent owed and equity room cannot be negative")
    rent = min(amount, rent_owed)
    equity = min(amount - rent, equity_room)
    return SplitParts(rent=rent, equity=equity, unapplied=amount - rent - equity)


def ownership_pct(equity: int, price: int) -> Decimal:
    """equity / price * 100, rounded DOWN to 0.01 and capped at 100.00 (never overstated)."""
    if price <= 0:
        raise ValueError("price must be positive")
    if equity <= 0:
        return Decimal("0.00")
    with localcontext() as ctx:
        ctx.prec = 40
        pct = (Decimal(equity) * 100 / Decimal(price)).quantize(_CENT, rounding=ROUND_DOWN)
    return min(pct, _HUNDRED)
