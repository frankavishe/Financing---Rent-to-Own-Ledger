"""The SMS adapter boundary (phase 007). Services only call `SmsSender.send`."""

from typing import Protocol


class SmsSender(Protocol):
    def send(
        self, to_phone: str, to_name: str, message: str, *, recipient_id: str | None = None
    ) -> None:
        """Deliver `message`. Implementations never log the phone number or the message.

        `recipient_id` (the user id) lets the dev outbox show each person their own messages.
        """
        ...
