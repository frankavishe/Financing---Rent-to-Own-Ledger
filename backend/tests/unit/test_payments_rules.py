import json

import pytest

from app.adapters.payments.mock import SIGNATURE_HEADER, MockMobileMoneyProvider
from app.domain.ledger import MAX_AMOUNT
from app.domain.payments import (
    InvalidPayment,
    generate_control_number,
    is_valid_control_number,
    luhn_check_digit,
    luhn_valid,
    mask_msisdn,
    normalize_control_number,
)

SECRET = "unit-test-secret-0123456789"


# ---- control numbers -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("payload", "digit"),
    [("7992739871", "3"), ("4539578763621486"[:-1], "6"), ("90000000000", "1"), ("0", "0")],
)
def test_luhn_known_vectors(payload: str, digit: str) -> None:
    assert luhn_check_digit(payload) == digit
    assert luhn_valid(payload + digit)


def test_generated_numbers_are_valid() -> None:
    numbers = {generate_control_number() for _ in range(200)}
    assert len(numbers) > 190  # random, not sequential
    for n in numbers:
        assert len(n) == 12 and n.isdigit() and n.startswith("9")
        assert is_valid_control_number(n)


def test_single_digit_typo_is_detected() -> None:
    n = generate_control_number()
    for i in range(12):
        typo = n[:i] + str((int(n[i]) + 1) % 10) + n[i + 1 :]
        assert not is_valid_control_number(typo)


@pytest.mark.parametrize("bad", ["", "12345", "90000000000a", "9000000000008", "900000000009"])
def test_invalid_control_numbers(bad: str) -> None:
    assert not is_valid_control_number(bad)


def test_normalize_strips_spaces_and_dashes() -> None:
    assert normalize_control_number(" 9000 0000-0008 ") == "900000000008"
    assert normalize_control_number(None) == ""


# ---- masking -------------------------------------------------------------------------------


@pytest.mark.parametrize("raw", ["255712345123", "+255712345123", "0712345123"])
def test_mask_msisdn(raw: str) -> None:
    assert mask_msisdn(raw) == "+255 7•• ••• 123"


@pytest.mark.parametrize("raw", [None, "", "garbage", "12345", "+254712345678"])
def test_mask_unknown(raw) -> None:
    assert mask_msisdn(raw) == "unknown"


# ---- mock adapter --------------------------------------------------------------------------


@pytest.fixture
def provider() -> MockMobileMoneyProvider:
    return MockMobileMoneyProvider(SECRET)


def _body(**overrides) -> bytes:
    data = {
        "transaction_id": "MM-1",
        "reference": "900000000008",
        "amount": 1000,
        "currency": "TZS",
        "msisdn": "255712345123",
        "paid_at": "2026-12-15T09:30:00Z",
    }
    data.update(overrides)
    return json.dumps({k: v for k, v in data.items() if v is not ...}).encode()


def test_signature_roundtrip(provider: MockMobileMoneyProvider) -> None:
    raw, headers = provider.build({"transaction_id": "MM-1"})
    assert provider.verify(raw, headers)
    assert provider.verify(raw, {SIGNATURE_HEADER.lower(): headers[SIGNATURE_HEADER]})


def test_signature_rejections(provider: MockMobileMoneyProvider) -> None:
    raw, headers = provider.build({"transaction_id": "MM-1", "amount": 1000})
    assert not provider.verify(raw, {})
    assert not provider.verify(raw, {SIGNATURE_HEADER: "00"})
    assert not provider.verify(raw.replace(b"1000", b"9000"), headers)  # tampered body
    other = MockMobileMoneyProvider("another-secret-0123456789")
    assert not other.verify(raw, headers)


def test_parse_valid(provider: MockMobileMoneyProvider) -> None:
    p = provider.parse(_body())
    assert (p.provider, p.provider_txn_id, p.control_number_raw) == ("mock", "MM-1", "900000000008")
    assert (p.amount, p.currency) == (1000, "TZS")
    assert p.payer_masked == "+255 7•• ••• 123"
    assert p.paid_at is not None and p.paid_at.tzinfo is not None
    assert "712345123" not in repr(p)  # raw MSISDN never leaves the adapter


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"amount": 1000.5}, "whole number"),
        ({"amount": 1000.0}, "whole number"),
        ({"amount": True}, "whole number"),
        ({"amount": "1000"}, "whole number"),
        ({"amount": 0}, "positive"),
        ({"amount": -5}, "positive"),
        ({"amount": MAX_AMOUNT + 1}, "too large"),
        ({"currency": "KES"}, "currency"),
        ({"reference": ...}, "reference"),
        ({"reference": "  "}, "reference"),
    ],
)
def test_parse_invalid_content_keeps_txn_id(
    provider: MockMobileMoneyProvider, overrides: dict, reason: str
) -> None:
    with pytest.raises(InvalidPayment) as exc:
        provider.parse(_body(**overrides))
    assert reason in exc.value.reason.lower()
    assert exc.value.provider_txn_id == "MM-1"
    assert exc.value.fields["payer_masked"] == "+255 7•• ••• 123"


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"[1,2]",
        _body(transaction_id=...),
        _body(transaction_id=""),
        _body(transaction_id=123),
        _body(transaction_id="X" * 51),
    ],
)
def test_parse_unidentifiable(provider: MockMobileMoneyProvider, raw: bytes) -> None:
    with pytest.raises(InvalidPayment) as exc:
        provider.parse(raw)
    assert exc.value.provider_txn_id is None
