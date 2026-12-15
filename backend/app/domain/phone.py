import re

# Characters people commonly type inside phone numbers.
_SEPARATORS = re.compile(r"[\s\-.()]")
# Tanzanian mobile numbers: 9 digits after +255, starting with 6 or 7.
_PATTERNS = (
    re.compile(r"^0([67]\d{8})$"),
    re.compile(r"^255([67]\d{8})$"),
    re.compile(r"^\+255([67]\d{8})$"),
)


def normalize_tz_phone(raw: str) -> str:
    """Normalize a Tanzanian mobile number to E.164 (+255XXXXXXXXX).

    Raises ValueError for anything that is not a Tanzanian mobile number. The error message
    never echoes the input (it may be personal data).
    """
    compact = _SEPARATORS.sub("", raw or "")
    for pattern in _PATTERNS:
        m = pattern.match(compact)
        if m:
            return f"+255{m.group(1)}"
    raise ValueError("Enter a valid Tanzanian mobile number, e.g. 0712 345 678")
