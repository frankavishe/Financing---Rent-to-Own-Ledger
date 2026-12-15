"""Payment-provider adapters. Only these modules know provider payload shapes."""

from app.adapters.payments.base import PaymentProvider
from app.adapters.payments.mock import MockMobileMoneyProvider
from app.core.config import get_settings


class UnknownProviderError(LookupError):
    pass


def get_provider(name: str) -> PaymentProvider:
    if name == MockMobileMoneyProvider.name:
        return MockMobileMoneyProvider(get_settings().mock_provider_secret)
    raise UnknownProviderError(name)


def get_mock_provider() -> MockMobileMoneyProvider:
    return MockMobileMoneyProvider(get_settings().mock_provider_secret)


__all__ = [
    "MockMobileMoneyProvider",
    "PaymentProvider",
    "UnknownProviderError",
    "get_mock_provider",
    "get_provider",
]
