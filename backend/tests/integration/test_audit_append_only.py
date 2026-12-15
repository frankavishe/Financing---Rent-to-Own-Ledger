import pytest
from sqlalchemy import Connection, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models import AuditLog, User
from tests.conftest import register

APPEND_ONLY = "audit_log is append-only"


def test_registration_writes_audit_without_pii(client, db: Session) -> None:
    register(client, phone="0712345678")
    user = db.scalars(select(User)).one()
    [entry] = db.scalars(select(AuditLog)).all()
    assert entry.action == "user.registered"
    assert entry.actor_type == "user"
    assert entry.actor_id == user.id
    assert entry.entity_type == "user"
    assert entry.entity_id == str(user.id)
    assert entry.details == {"roles": ["tenant"], "source": "self"}
    assert entry.occurred_at.tzinfo is not None
    serialized = str(entry.details)
    assert "712345678" not in serialized and "password" not in serialized


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_log SET action = 'tampered'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
    ],
)
def test_audit_log_rejects_mutation(client, connection: Connection, statement: str) -> None:
    register(client)  # ensure at least one row exists
    with pytest.raises(DBAPIError, match=APPEND_ONLY):
        with connection.begin_nested():
            connection.execute(text(statement))
