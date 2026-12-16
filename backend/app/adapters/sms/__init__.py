"""SMS adapters. Only the mock exists until real integrations (phase 011+)."""

from app.adapters.sms.base import SmsSender
from app.adapters.sms.mock import MockSmsSender, OutboxMessage

_sender = MockSmsSender()


def get_sms_sender() -> MockSmsSender:
    """The process-wide sender (a module singleton, so the dev outbox survives requests)."""
    return _sender


def clear() -> None:
    """Empty the dev outbox (tests)."""
    _sender.clear()


__all__ = ["MockSmsSender", "OutboxMessage", "SmsSender", "clear", "get_sms_sender"]
