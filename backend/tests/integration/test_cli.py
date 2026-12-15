from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli import main
from app.models import AuditLog, JournalEntry, LedgerAccount, User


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


# ---- ledger commands (Phase 002) -----------------------------------------------------------


def _tenant(db: Session) -> User:
    _run(
        db,
        "create-user",
        "--phone",
        "0712345678",
        "--name",
        "Amina Juma",
        "--role",
        "tenant",
        "--password",
        "supersecret1",
    )
    return db.scalars(select(User)).one()


def test_create_account_with_owner(db: Session, capsys) -> None:
    tenant = _tenant(db)
    code = _run(
        db,
        "create-account",
        "--code",
        "2100-T1",
        "--name",
        "Tenant escrow",
        "--type",
        "liability",
        "--owner-phone",
        "0712345678",
    )
    assert code == 0
    account = db.scalars(select(LedgerAccount).where(LedgerAccount.code == "2100-T1")).one()
    assert account.owner_user_id == tenant.id
    assert account.type == "liability"
    [audit] = _audit(db, "ledger.account_created")
    assert audit.actor_type == "operator"
    out = capsys.readouterr()
    assert "2100-T1" in out.out
    assert "712345678" not in out.out + out.err


def test_create_account_errors(db: Session) -> None:
    base = ["create-account", "--code", "X-1", "--name", "Thing"]
    assert _run(db, *base, "--type", "cash") != 0
    assert _run(db, *base, "--type", "asset", "--owner-phone", "0712999999") != 0
    assert _run(db, *base, "--type", "asset") == 0
    assert _run(db, *base, "--type", "asset") != 0  # duplicate code


def _post(db: Session, ref: str, *lines: str) -> int:
    argv = ["post-entry", "--description", "Demo rent", "--reference", ref]
    for line in lines:
        argv += ["--line", line]
    return _run(db, *argv)


def test_post_and_reverse_entry(db: Session, capsys) -> None:
    assert _run(db, "create-account", "--code", "4000", "--name", "Rent", "--type", "income") == 0
    assert _post(db, "CLI-1", "1100:D:50000", "4000:C:50000") == 0
    entry = db.scalars(select(JournalEntry).where(JournalEntry.source_ref == "CLI-1")).one()
    assert entry.actor_type == "operator"
    assert f"#{entry.entry_no}" in capsys.readouterr().out

    assert _run(db, "reverse-entry", "--entry-no", str(entry.entry_no), "--reason", "Demo") == 0
    reversal = db.scalars(
        select(JournalEntry).where(JournalEntry.reverses_entry_id == entry.id)
    ).one()
    assert [(p.side, p.amount) for p in reversal.postings] == [("C", 50000), ("D", 50000)]
    assert _audit(db, "ledger.entry_reversed")[0].actor_type == "operator"

    # second reversal and unknown entry fail
    assert _run(db, "reverse-entry", "--entry-no", str(entry.entry_no), "--reason", "Again") != 0
    assert _run(db, "reverse-entry", "--entry-no", "999999999", "--reason", "Nope") != 0


def test_post_entry_errors(db: Session) -> None:
    assert _post(db, "BAD-1", "1100:D:500", "3000:C:400") != 0  # unbalanced
    assert _post(db, "BAD-2", "1100:D:500", "3000-C-500") != 0  # bad line format
    assert _post(db, "BAD-3", "1100:D:5.5", "3000:C:5.5") != 0  # not whole shillings
    assert _post(db, "BAD-4", "1100:D:500", "NOPE:C:500") != 0  # unknown account code
    assert _post(db, "BAD-5", "1100:X:500", "3000:C:500") != 0  # bad side
    assert db.scalars(select(JournalEntry)).first() is None
