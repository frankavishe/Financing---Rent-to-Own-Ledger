import pytest

from app.domain.phone import normalize_tz_phone


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0712345678", "+255712345678"),
        ("0612345678", "+255612345678"),
        ("255712345678", "+255712345678"),
        ("+255712345678", "+255712345678"),
        ("+255 712-345-678", "+255712345678"),
        ("0712 345 678", "+255712345678"),
        ("(0754) 123.456", "+255754123456"),
        ("  0687654321  ", "+255687654321"),
    ],
)
def test_accepts_tanzanian_mobile_formats(raw: str, expected: str) -> None:
    assert normalize_tz_phone(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "07123456",  # too short
        "07123456789",  # too long
        "0222123456",  # landline prefix
        "0512345678",  # not a 6/7 mobile prefix
        "+254712345678",  # Kenya
        "712345678",  # missing leading 0 / country code
        "07123abc78",
        "++255712345678",
    ],
)
def test_rejects_invalid_numbers(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_tz_phone(raw)
