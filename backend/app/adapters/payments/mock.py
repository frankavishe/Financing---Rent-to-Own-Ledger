"""Mock mobile-money provider used in development and tests (constitution VI).

Notification body (JSON):
    {"transaction_id": "MM-0001", "reference": "912345678903", "amount": 250000,
     "currency": "TZS", "msisdn": "255712345123", "paid_at": "2026-12-15T09:30:00Z"}
Header `X-Mock-Signature`: hex HMAC-SHA256 of the raw body bytes, keyed with
MOCK_PROVIDER_SECRET - the same shape as real aggregators' webhook signatures.
"""

import hashlib
import hmac
import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from app.domain.ledger import CURRENCY, MAX_AMOUNT
from app.domain.payments import InboundPayment, InvalidPayment, mask_msisdn

SIGNATURE_HEADER = "X-Mock-Signature"
MAX_TXN_ID = 50  # "mock:" + id must fit journal_entries.source_ref (64)
MAX_REFERENCE = 64


class MockMobileMoneyProvider:
    name = "mock"

    def __init__(self, secret: str):
        self._key = secret.encode("utf-8")

    # ---- signing -------------------------------------------------------------------------

    def sign(self, raw_body: bytes) -> str:
        return hmac.new(self._key, raw_body, hashlib.sha256).hexdigest()

    def verify(self, raw_body: bytes, headers: Mapping[str, str]) -> bool:
        supplied = _header(headers, SIGNATURE_HEADER)
        if not supplied:
            return False
        return hmac.compare_digest(self.sign(raw_body), supplied.strip().lower())

    def build(self, payload: Mapping[str, Any]) -> tuple[bytes, dict[str, str]]:
        """Serialize and sign a notification (simulator / tests)."""
        raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        return raw, {SIGNATURE_HEADER: self.sign(raw)}

    # ---- parsing -------------------------------------------------------------------------

    def parse(self, raw_body: bytes) -> InboundPayment:
        try:
            data = json.loads(raw_body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise InvalidPayment("Malformed notification") from None
        if not isinstance(data, dict):
            raise InvalidPayment("Malformed notification")

        txn_id = data.get("transaction_id")
        if not isinstance(txn_id, str) or not txn_id.strip() or len(txn_id.strip()) > MAX_TXN_ID:
            raise InvalidPayment("Malformed notification")
        txn_id = txn_id.strip()

        reference = data.get("reference")
        reference = reference.strip()[:MAX_REFERENCE] if isinstance(reference, str) else None
        amount = data.get("amount")
        currency = data.get("currency")
        msisdn = data.get("msisdn")
        payer_masked = mask_msisdn(msisdn if isinstance(msisdn, str) else None)
        paid_at = _parse_time(data.get("paid_at"))

        amount_ok = isinstance(amount, int) and not isinstance(amount, bool)
        fields = {
            "control_number_raw": reference,
            "amount": amount if amount_ok and 0 < amount <= MAX_AMOUNT else None,
            "currency": currency if isinstance(currency, str) and len(currency) == 3 else None,
            "payer_masked": payer_masked,
            "paid_at": paid_at,
        }

        def reject(reason: str) -> InvalidPayment:
            return InvalidPayment(reason, txn_id, **fields)

        if not reference:
            raise reject("Missing reference")
        if not amount_ok:
            raise reject("Amount must be a whole number of shillings")
        if amount <= 0:
            raise reject("Amount must be positive")
        if amount > MAX_AMOUNT:
            raise reject("Amount is too large")
        if currency != CURRENCY:
            raise reject("Unsupported currency")

        return InboundPayment(
            provider=self.name,
            provider_txn_id=txn_id,
            control_number_raw=reference,
            amount=amount,
            currency=CURRENCY,
            payer_masked=payer_masked,
            paid_at=paid_at,
        )


def _header(headers: Mapping[str, str], name: str) -> str | None:
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return None


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None
