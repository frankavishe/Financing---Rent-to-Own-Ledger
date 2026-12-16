"""In-memory SMS outbox for development and tests (phase 007, research R7).

Per process only: the CLI cannot read it. It keeps the masked phone, never the number, and
logs nothing.
"""

from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock

from app.domain.chama import mask_destination

OUTBOX_LIMIT = 200


@dataclass(frozen=True, slots=True)
class OutboxMessage:
    to_masked: str
    to_name: str
    message: str
    sent_at: datetime
    recipient_id: str | None


class MockSmsSender:
    def __init__(self) -> None:
        self._outbox: deque[OutboxMessage] = deque(maxlen=OUTBOX_LIMIT)
        self._lock = Lock()

    def send(
        self, to_phone: str, to_name: str, message: str, *, recipient_id: str | None = None
    ) -> None:
        item = OutboxMessage(
            to_masked=mask_destination(to_phone),
            to_name=to_name,
            message=message,
            sent_at=datetime.now(UTC),
            recipient_id=recipient_id,
        )
        with self._lock:
            self._outbox.appendleft(item)  # newest first

    def messages(self, recipient_id: str | None = None) -> list[OutboxMessage]:
        with self._lock:
            items = list(self._outbox)
        if recipient_id is None:
            return items
        return [m for m in items if m.recipient_id == recipient_id]

    def clear(self) -> None:
        with self._lock:
            self._outbox.clear()
