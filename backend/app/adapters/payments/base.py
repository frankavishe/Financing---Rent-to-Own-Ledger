"""The payment-provider adapter boundary.

Everything provider-specific (payload shape, signature scheme, header names) lives behind
this protocol. Domain and service code only ever see `InboundPayment` / `InvalidPayment`.
"""

from collections.abc import Mapping
from typing import Protocol

from app.domain.payments import InboundPayment


class PaymentProvider(Protocol):
    name: str

    def verify(self, raw_body: bytes, headers: Mapping[str, str]) -> bool:
        """True only if the notification is authentically from this provider."""
        ...

    def parse(self, raw_body: bytes) -> InboundPayment:
        """Translate a verified notification.

        Raises `InvalidPayment` for unacceptable content; `provider_txn_id` is None when the
        notification cannot be identified at all.
        """
        ...
