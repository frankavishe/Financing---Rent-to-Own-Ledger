from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli import main
from app.models import AuditLog, User


def _run(db: Session, *argv: str) -> int:
    return main(list(argv), session_factory=lambda: db)


def _audit(db: Session, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def test_create_user_with_elevated_roles(db: Session, capsys) -> None:
    code = _run(
        db,
        "create-user",
        "--phone",
        "0754000111",
        "--name",
        "Ops Admin",
        "--role",
        "platform_admin",
        "--role",
        "lender",
        "--password",
        "supersecret1",
    )
    assert code == 0
    user = db.scalars(select(User)).one()
    assert user.phone_e164 == "+255754000111"
    assert user.roles == ["lender", "platform_admin"]
    [entry] = _audit(db, "user.created_by_operator")
    assert entry.actor_type == "operator"
    assert entry.entity_id == str(user.id)
    assert "0754000111" not in capsys.readouterr().out  # no phone echoed


def test_grant_role_adds_role_and_audits_once(db: Session) -> None:
    _run(
        db,
        "create-user",
        "--phone",
        "0754000111",
        "--name",
        "Mama Neema",
        "--role",
        "tenant",
        "--password",
        "supersecret1",
    )

    assert _run(db, "grant-role", "--phone", "+255754000111", "--role", "chama_admin") == 0
    user = db.scalars(select(User)).one()
    assert user.roles == ["tenant", "chama_admin"]
    assert len(_audit(db, "user.role_granted")) == 1

    # Granting the same role again is a no-op without a new audit row.
    assert _run(db, "grant-role", "--phone", "0754000111", "--role", "chama_admin") == 0
    assert len(_audit(db, "user.role_granted")) == 1


def test_cli_errors_exit_non_zero(db: Session) -> None:
    assert _run(db, "grant-role", "--phone", "0754999999", "--role", "lender") != 0
    assert _run(db, "grant-role", "--phone", "nonsense", "--role", "lender") != 0
    _run(
        db,
        "create-user",
        "--phone",
        "0754000111",
        "--name",
        "A B",
        "--role",
        "tenant",
        "--password",
        "supersecret1",
    )
    assert _run(db, "grant-role", "--phone", "0754000111", "--role", "king") != 0
    assert (
        _run(
            db,
            "create-user",
            "--phone",
            "0754000111",
            "--name",
            "Dup",
            "--role",
            "tenant",
            "--password",
            "supersecret1",
        )
        != 0
    )
    assert (
        _run(
            db,
            "create-user",
            "--phone",
            "0754000222",
            "--name",
            "Short",
            "--role",
            "tenant",
            "--password",
            "short",
        )
        != 0
    )
