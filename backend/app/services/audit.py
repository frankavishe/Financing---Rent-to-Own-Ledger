import uuid
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.models.audit import AuditLog

ActorType = Literal["user", "operator", "system"]


def record_audit(
    db: Session,
    *,
    actor_type: ActorType,
    actor_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: str,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an audit row in the caller's transaction.

    `details` must never contain phone numbers, passwords or other identity data.
    """
    entry = AuditLog(
        actor_type=actor_type,
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details or {},
    )
    db.add(entry)
    return entry
