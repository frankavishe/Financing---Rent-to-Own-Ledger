import uuid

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


# ---- payments (Phase 003) ------------------------------------------------------------------


def _payments_tenant(db: Session, phone: str = "0712345123"):
    from tests.conftest import make_tenant

    return make_tenant(db, phone)


def test_issue_control_number(db: Session, capsys) -> None:
    from app.models import ControlNumber

    tenant = _payments_tenant(db)
    assert _run(db, "issue-control-number", "--phone", "0712345123") == 0
    out = capsys.readouterr().out
    control = db.scalars(select(ControlNumber)).one()
    assert control.tenant_user_id == tenant.id
    assert out.strip() == control.number
    assert "712345123" not in out

    assert _run(db, "issue-control-number", "--phone", "0712345123") == 0
    assert capsys.readouterr().out.strip() == f"already issued: {control.number}"
    [audit] = _audit(db, "payments.control_number_issued")
    assert audit.actor_type == "operator"


def test_issue_control_number_errors(db: Session, capsys) -> None:
    from tests.conftest import make_user

    assert _run(db, "issue-control-number", "--phone", "0719000000") == 1
    make_user(db, ["landlord"], "0718000000")
    assert _run(db, "issue-control-number", "--phone", "0718000000") == 1
    err = capsys.readouterr().err
    assert "not a tenant" in err
    assert "718000000" not in err and "719000000" not in err


def test_simulate_payment(db: Session, capsys) -> None:
    _payments_tenant(db)
    _run(db, "issue-control-number", "--phone", "0712345123")
    number = capsys.readouterr().out.strip()

    args = (
        *("simulate-payment", "--control-number", number),
        *("--amount", "50000", "--txn-id", "CLI-1"),
    )
    assert _run(db, *args) == 0
    out = capsys.readouterr().out
    assert out.startswith("matched entry #") and "CLI-1" in out
    assert _run(db, *args) == 0
    assert capsys.readouterr().out.startswith("duplicate matched entry #")

    assert _run(db, "simulate-payment", "--control-number", "x", "--amount", "10.5") == 1
    assert _run(db, "simulate-payment", "--control-number", "x", "--amount", "0") == 1
    bad_txn = ("--amount", "5", "--txn-id", "bad id")
    assert _run(db, "simulate-payment", "--control-number", "x", *bad_txn) == 1


def test_simulate_payment_disabled(db: Session, capsys, monkeypatch) -> None:
    from app.core.config import get_settings

    prod = get_settings().model_copy(update={"app_env": "production"})
    monkeypatch.setattr("app.cli.get_settings", lambda: prod)
    assert _run(db, "simulate-payment", "--control-number", "x", "--amount", "5") == 1
    assert "disabled" in capsys.readouterr().err


# ---- rent-to-own (Phase 004) ---------------------------------------------------------------


def _rto_parties(db: Session):
    from tests.conftest import make_landlord, make_tenant

    return make_tenant(db, "0715000666"), make_landlord(db, "0754222333")


def _create_agreement(db: Session, *extra: str, price: str = "30000000") -> int:
    return _run(
        db,
        "create-agreement",
        "--tenant-phone",
        "0715000666",
        "--landlord-phone",
        "0754222333",
        "--property",
        "Kibaha unit 3",
        "--price",
        price,
        "--rent",
        "150000",
        "--start",
        "2027-01-01",
        *extra,
    )


def test_create_agreement(db: Session, capsys) -> None:
    from app.models import RtoAgreement

    _rto_parties(db)
    assert _create_agreement(db) == 0
    out = capsys.readouterr().out
    agreement = db.scalars(select(RtoAgreement)).one()
    assert out.strip() == f"agreement {agreement.id} escrow 2200-{agreement.id.hex[:12]}"
    for needle in ("715000666", "754222333"):
        assert needle not in out
    [audit] = _audit(db, "rto.agreement_created")
    assert audit.actor_type == "operator" and audit.actor_id is None


def test_create_agreement_errors(db: Session, capsys) -> None:
    _rto_parties(db)
    assert _create_agreement(db) == 0
    assert _create_agreement(db) == 1  # duplicate active agreement
    err = capsys.readouterr().err
    assert "already has an active agreement" in err
    assert _create_agreement(db, price="100000") == 1  # rent >= price
    assert _create_agreement(db, price="abc") == 1
    err = capsys.readouterr().err
    assert "Rent must be less than the purchase price" in err
    assert "price must be a positive whole number" in err
    for needle in ("715000666", "754222333"):
        assert needle not in err


# ---- missed-payment rules (Phase 005) ------------------------------------------------------


def test_create_agreement_with_late_terms(db: Session, capsys) -> None:
    from app.models import RtoAgreement

    _rto_parties(db)
    code = _create_agreement(
        db, "--grace-days", "3", "--late-fee-pct", "2.5", "--default-after", "2"
    )
    assert code == 0
    agreement = db.scalars(select(RtoAgreement)).one()
    assert (agreement.grace_days, agreement.late_fee_bps, agreement.default_after_months) == (
        3,
        250,
        2,
    )


def test_create_agreement_rejects_bad_late_terms(db: Session, capsys) -> None:
    _rto_parties(db)
    assert _create_agreement(db, "--late-fee-pct", "30") == 1
    assert _create_agreement(db, "--grace-days", "29") == 1
    assert _create_agreement(db, "--default-after", "x") == 1
    err = capsys.readouterr().err
    assert "Late fee must be between 0.00% and 25.00%" in err
    assert "Grace period must be between 0 and 28 days" in err
    assert "default-after must be a whole number" in err


def test_assess_late(db: Session, capsys) -> None:
    from app.models import RtoLateFee

    _rto_parties(db)
    assert _create_agreement(db, "--start", "2026-03-05") == 0  # later --start wins
    capsys.readouterr()
    assert _run(db, "assess-late") == 0
    out = capsys.readouterr().out
    fees = db.scalars(select(RtoLateFee)).all()
    assert len(fees) >= 3
    assert out.startswith(f"checked 1 agreements, charged {len(fees)} fees, total TZS ")
    assert _run(db, "assess-late") == 0
    assert "charged 0 fees" in capsys.readouterr().out
    [run, _] = _audit(db, "rto.late_check_run")
    assert run.actor_type == "operator"
    for needle in ("715000666", "754222333"):
        assert needle not in out


def test_simulate_payment_received_at(db: Session, capsys) -> None:
    from tests.conftest import issue_number

    tenant, _ = _rto_parties(db)
    number = issue_number(db, tenant)
    base = ("simulate-payment", "--control-number", number, "--amount", "1000")
    assert _run(db, *base, "--received-at", "2099-01-01T10:00:00+03:00") == 1
    assert _run(db, *base, "--received-at", "2026-03-01T10:00:00") == 1  # no timezone
    assert _run(db, *base, "--received-at", "yesterday") == 1
    err = capsys.readouterr().err
    assert "cannot be in the future" in err and "must include a timezone" in err
    assert (
        _run(db, *base, "--txn-id", "SIM-BACK", "--received-at", "2026-03-01T10:00:00+03:00") == 0
    )
    from app.models import PaymentEvent

    event = db.scalars(select(PaymentEvent)).one()
    assert event.received_at.isoformat().startswith("2026-03-01T07:00:00")


# ---- co-buying (Phase 006) -----------------------------------------------------------------


def test_add_and_remove_co_buyer(db: Session, capsys) -> None:
    from app.models import RtoAgreement
    from tests.conftest import make_tenant

    _rto_parties(db)
    assert _create_agreement(db) == 0
    agreement = db.scalars(select(RtoAgreement)).one()
    juma = make_tenant(db, "0713000444", "Juma Ali")
    capsys.readouterr()

    assert _run(db, "add-co-buyer", "--agreement", str(agreement.id), "--phone", "0713000444") == 0
    out = capsys.readouterr().out
    assert out.strip() == f"added co-buyer; agreement {agreement.id} now has 2 co-buyers"

    code = _run(
        db,
        "remove-co-buyer",
        "--agreement",
        str(agreement.id),
        "--user",
        str(juma.id),
        "--reason",
        "Added by mistake",
    )
    assert code == 0
    out = capsys.readouterr().out
    assert out.strip() == f"removed co-buyer; agreement {agreement.id} now has 1 co-buyers"
    [added] = _audit(db, "rto.co_buyer_added")
    [removed] = _audit(db, "rto.co_buyer_removed")
    assert added.actor_type == removed.actor_type == "operator"
    assert removed.details["reason"] == "Added by mistake"


def test_co_buyer_refusals(db: Session, capsys) -> None:
    from app.models import RtoAgreement
    from tests.conftest import make_tenant

    tenant, _ = _rto_parties(db)
    assert _create_agreement(db) == 0
    agreement = db.scalars(select(RtoAgreement)).one()
    make_tenant(db, "0713000444", "Juma Ali")
    a = str(agreement.id)
    capsys.readouterr()

    assert _run(db, "add-co-buyer", "--agreement", a, "--phone", "0715000666") == 1
    assert _run(db, "add-co-buyer", "--agreement", a, "--phone", "0754222333") == 1
    assert _run(db, "add-co-buyer", "--agreement", a, "--phone", "0799999999") == 1
    assert _run(db, "add-co-buyer", "--agreement", "nope", "--phone", "0713000444") == 1
    remove = ("remove-co-buyer", "--agreement", a, "--user", str(tenant.id), "--reason")
    assert _run(db, *remove, "Lead leaves") == 1
    assert _run(db, *remove, "x") == 1
    err = capsys.readouterr().err
    for message in (
        "Already a co-buyer on an active agreement",
        "The landlord cannot be a co-buyer",
        "No user with that phone",
        "agreement must be a uuid",
        "The lead co-buyer cannot be removed",
        "Reason must be 3-500 characters",
    ):
        assert message in err
    for needle in ("715000666", "754222333", "713000444", "799999999"):
        assert needle not in err


# ---- chama (phase 007) ---------------------------------------------------------------------


def _chama_admins(db: Session) -> None:
    from tests.conftest import make_user

    for i in (1, 2, 3, 4):
        make_user(db, ["chama_admin"], f"075630000{i}", f"Admin{i} Juma")


def _created_id(out: str) -> str:
    return out.split()[2]


def test_chama_create_admins_and_members(db: Session, capsys) -> None:
    from tests.conftest import make_user

    _chama_admins(db)
    admins = ["--admin", "0756300001", "--admin", "0756300002", "--admin", "0756300003"]
    assert _run(db, "chama", "create", "--name", "Kibaha Land Group", *admins, "--quorum", "2") == 0
    out = capsys.readouterr().out
    assert out.strip().endswith("(2 of 3)")
    chama_id = _created_id(out)

    assert _run(db, "chama", "add-admin", "--chama", chama_id, "--phone", "0756300004") == 0
    out = capsys.readouterr().out
    assert out.strip() == f"chama {chama_id} now has 4 admins (quorum 2)"
    admin = db.scalars(select(User).where(User.phone_e164 == "+255756300001")).one()
    assert _run(db, "chama", "remove-admin", "--chama", chama_id, "--user", str(admin.id)) == 0
    assert capsys.readouterr().out.strip() == f"chama {chama_id} now has 3 admins (quorum 2)"
    # 2 of 3 left: another removal would make the quorum unreachable
    other = db.scalars(select(User).where(User.phone_e164 == "+255756300002")).one()
    assert _run(db, "chama", "remove-admin", "--chama", chama_id, "--user", str(other.id)) == 1
    err = capsys.readouterr().err
    assert "quorum unreachable" in err

    make_user(db, ["chama_member"], "0713300001", "Mwajuma Said")
    assert _run(db, "chama", "add-member", "--chama", chama_id, "--phone", "0713300001") == 0
    out = capsys.readouterr().out
    assert out.startswith("added member; control number ")
    assert _run(db, "chama", "add-member", "--chama", chama_id, "--phone", "0713300001") == 1
    captured = capsys.readouterr()
    assert "Already a member" in captured.err
    for text_out in (out, captured.err):
        assert "0713300001" not in text_out and "713300001" not in text_out


def test_chama_create_refusals(db: Session, capsys) -> None:
    _chama_admins(db)
    two = ["--admin", "0756300001", "--admin", "0756300002"]
    assert _run(db, "chama", "create", "--name", "Kibaha", *two, "--quorum", "2") == 1
    assert "Quorum must be at least 2" in capsys.readouterr().err
    three = [*two, "--admin", "0756300009"]
    assert _run(db, "chama", "create", "--name", "Kibaha", *three, "--quorum", "2") == 1
    assert "No user with that phone" in capsys.readouterr().err


def test_chama_payees_and_requests(db: Session, capsys) -> None:
    from datetime import timedelta

    from app.services import chama as chama_service
    from tests.conftest import make_chama

    add = [
        "chama",
        "add-payee",
        "--name",
        "Mzee Salum Land Sales",
        "--kind",
        "land_seller",
        "--destination-kind",
        "mobile_money",
        "--destination",
        "0713000123",
    ]
    assert _run(db, *add) == 0
    out = capsys.readouterr().out
    assert out.strip().endswith("(unverified)")
    assert "713000123" not in out
    payee_id = out.split()[2]
    assert _run(db, "chama", "verify-payee", "--payee", payee_id) == 0
    assert capsys.readouterr().out.strip() == f"payee {payee_id} verified"

    chama, admins = make_chama(db, seed=7)
    # fund the pool directly with a manual entry so a request can be made
    from app.domain.ledger import Line, Side
    from app.services import ledger as ledger_service

    clearing = ledger_service.get_account_by_code(db, "1100")
    ledger_service.post_entry(
        db,
        lines=[
            Line(clearing.id, Side.DEBIT, 1_000_000),
            Line(chama.pool_account_id, Side.CREDIT, 1_000_000),
        ],
        description="Opening pool",
        source_ref="ADJ-CHAMA-CLI",
        actor_type="operator",
        actor_id=None,
    )
    request = chama_service.create_request(
        db,
        chama_id=chama.id,
        admin=admins[0],
        payee_id=uuid.UUID(payee_id),
        amount=400_000,
        purpose="Survey deposit",
    )
    assert _run(db, "chama", "list-requests", "--chama", str(chama.id)) == 0
    line = capsys.readouterr().out.strip()
    assert line == f"{request.id} pending TZS 400,000 0/2 Mzee Salum Land Sales"

    assert _run(db, "chama", "expire-requests") == 0
    assert capsys.readouterr().out.strip() == "expired 0 requests"
    chama_service.expire_requests(db, now=request.expires_at + timedelta(seconds=1))
    assert _run(db, "chama", "list-requests", "--chama", str(chama.id), "--status", "expired") == 0
    assert " expired " in capsys.readouterr().out

    assert _run(db, "chama", "revoke-payee", "--payee", payee_id, "--reason", "Closed") == 0
    assert (
        capsys.readouterr().out.strip() == f"payee {payee_id} revoked; 0 pending requests cancelled"
    )
    assert _run(db, "chama", "verify-payee", "--payee", payee_id) == 1
    assert "Payee is revoked" in capsys.readouterr().err
