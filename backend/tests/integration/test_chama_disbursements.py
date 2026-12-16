"""US3 and US4: quorum-approved disbursements with one-time codes; rejection, expiry and
cancellation release the reserve (FR-011 - FR-018, SC-001, SC-003)."""

import threading
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session

from app.adapters.payments import get_mock_provider
from app.adapters.sms import MockSmsSender
from app.domain.chama import ChamaRuleError
from app.models import AuditLog, JournalEntry
from app.models.chama import ChamaOtp, DisbursementRequest
from app.services import chama as chama_service
from app.services import payments as payments_service
from tests.conftest import (
    headers_for,
    last_code,
    make_chama,
    make_chama_member,
    make_payee,
    make_tenant,
    make_user,
    scratch_database,
    trial_balance_ok,
)

POOL = 10_000_000


def _fund(db: Session, number: str, amount: int, txn: str) -> None:
    payments_service.simulate(
        db, get_mock_provider(), enabled=True, control_number=number, amount=amount, txn_id=txn
    )


def _setup(db: Session, admins: int = 3, quorum: int = 2, seed: int = 0):
    chama, users = make_chama(db, admins=admins, quorum=quorum, seed=seed)
    _, control = make_chama_member(db, chama, f"07130{seed:02d}201")
    _fund(db, control.number, POOL, f"MM-F{seed}")
    payee = make_payee(db, destination=f"07130{seed:02d}123")
    return chama, users, payee


def _audits(db: Session, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def _request(db: Session, chama, admin, payee, amount: int = 8_000_000, **kw):
    return chama_service.create_request(
        db,
        chama_id=chama.id,
        admin=admin,
        payee_id=payee.id,
        amount=amount,
        purpose=kw.pop("purpose", "Deposit on 20 acres, Kibaha"),
        **kw,
    )


def _code(db: Session, chama, request, admin, sms, now=None) -> str:
    chama_service.issue_otp(
        db, chama_id=chama.id, request_id=request.id, admin=admin, sms=sms, now=now
    )
    return last_code(sms, admin)


def _decide(db: Session, chama, request, admin, code, decision="approve", **kw):
    return chama_service.decide(
        db,
        chama_id=chama.id,
        request_id=request.id,
        admin=admin,
        decision=decision,
        code=code,
        **kw,
    )


def _approve(db: Session, chama, request, admin, sms, now=None):
    code = _code(db, chama, request, admin, sms, now)
    return _decide(db, chama, request, admin, code, now=now)


def _reject(db: Session, chama, request, admin, sms, reason="Invoice does not match survey"):
    code = _code(db, chama, request, admin, sms)
    return _decide(db, chama, request, admin, code, "reject", reason=reason)


def _figures(db: Session, chama) -> tuple[int, int, int]:
    f = chama_service.figures(db, chama)
    return f.pool_balance, f.reserved, f.available


# ---- US3: requests -------------------------------------------------------------------------


def test_create_request_reserves(db: Session) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    assert request.status == "pending"
    assert request.expires_at - request.created_at == timedelta(days=7)
    assert _figures(db, chama) == (POOL, 8_000_000, 2_000_000)
    (audit,) = _audits(db, "chama.request_created")
    assert audit.details["amount"] == 8_000_000


def test_over_available_refused(db: Session) -> None:
    chama, admins, payee = _setup(db)
    _request(db, chama, admins[0], payee)
    with pytest.raises(chama_service.InsufficientAvailable) as info:
        _request(db, chama, admins[1], payee, amount=2_000_001)
    assert info.value.available == 2_000_000
    _request(db, chama, admins[1], payee, amount=2_000_000)  # exactly what is left


def test_unverified_or_revoked_payee_refused(db: Session) -> None:
    chama, admins, _ = _setup(db)
    unverified = make_payee(db, verified=False, name="New Surveyor", kind="surveyor")
    with pytest.raises(chama_service.PayeeNotVerified):
        _request(db, chama, admins[0], unverified)
    revoked = make_payee(db, name="Old Seller", destination="0713999123")
    chama_service.revoke_payee(
        db, payee_id=revoked.id, reason="Account closed", actor_type="operator", actor_id=None
    )
    with pytest.raises(chama_service.PayeeNotVerified):
        _request(db, chama, admins[0], revoked)
    with pytest.raises(chama_service.PayeeNotFound):
        chama_service.create_request(
            db,
            chama_id=chama.id,
            admin=admins[0],
            payee_id=uuid.uuid4(),
            amount=1,
            purpose="Survey",
        )


def test_non_admins_refused(db: Session) -> None:
    chama, _, payee = _setup(db)
    other, other_admins = make_chama(db, name="Other Group", seed=3)
    member = make_user(db, ["chama_member"], "0713777001")
    for person in (other_admins[0], member):
        with pytest.raises(chama_service.NotChamaAdmin):
            _request(db, chama, person, payee)
    assert other is not None


@pytest.mark.parametrize(("amount", "purpose"), [(0, "Survey fee"), (-5, "Survey fee"), (5, "ab")])
def test_amount_and_purpose_validated(db: Session, amount: int, purpose: str) -> None:
    chama, admins, payee = _setup(db)
    with pytest.raises(ChamaRuleError):
        _request(db, chama, admins[0], payee, amount=amount, purpose=purpose)


# ---- US3: one-time codes -------------------------------------------------------------------


def test_otp_issue_rules(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    with pytest.raises(chama_service.RequesterCannotDecide):
        chama_service.issue_otp(
            db, chama_id=chama.id, request_id=request.id, admin=admins[0], sms=sms
        )
    sent = chama_service.issue_otp(
        db, chama_id=chama.id, request_id=request.id, admin=admins[1], sms=sms
    )
    assert sent.sent_to == "•••• " + admins[1].phone_e164[-3:]
    (message,) = sms.messages(str(admins[1].id))
    assert message.message.startswith("Kibaha Land Group: code ")
    assert "approves TZS 8,000,000 to Mzee Salum Land Sales. Valid 5 min." in message.message
    assert admins[1].phone_e164 not in message.to_masked
    first = last_code(sms, admins[1])
    chama_service.issue_otp(db, chama_id=chama.id, request_id=request.id, admin=admins[1], sms=sms)
    rows = list(db.scalars(select(ChamaOtp).where(ChamaOtp.admin_user_id == admins[1].id)))
    assert len(rows) == 2
    assert sum(1 for r in rows if r.superseded_at is not None) == 1
    # the superseded code no longer works (unless the new one happens to be equal)
    second = last_code(sms, admins[1])
    if first != second:
        with pytest.raises(chama_service.InvalidCode):
            _decide(db, chama, request, admins[1], first)
    (audit, _) = _audits(db, "chama.otp_issued")
    assert first not in str(audit.details) and second not in str(audit.details)
    assert all(r.code_hmac not in (first, second) for r in rows)


def _wrong(code: str) -> str:
    return f"{(int(code) + 1) % 1_000_000:06d}"


def test_wrong_code_counts_and_locks(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    code = _code(db, chama, request, admins[1], sms)
    for attempts_left in (4, 3, 2, 1):
        with pytest.raises(chama_service.InvalidCode) as info:
            _decide(db, chama, request, admins[1], _wrong(code))
        assert info.value.attempts_left == attempts_left
    with pytest.raises(chama_service.CodeLocked):
        _decide(db, chama, request, admins[1], _wrong(code))
    with pytest.raises(chama_service.CodeLocked):  # even the right code, once locked
        _decide(db, chama, request, admins[1], code)
    assert len(_audits(db, "chama.otp_failed")) == 5
    assert len(_audits(db, "chama.otp_locked")) == 1
    # a new code works
    _approve(db, chama, request, admins[1], sms)
    db.refresh(request)
    assert [d.admin_user_id for d in request.decisions] == [admins[1].id]


def test_expired_code_refused(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    issued = datetime.now(UTC)
    code = _code(db, chama, request, admins[1], sms, now=issued)
    with pytest.raises(chama_service.InvalidCode):
        _decide(db, chama, request, admins[1], code, now=issued + timedelta(minutes=6))


def test_code_bound_to_request_and_admin(
    db: Session, sms: MockSmsSender, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every code is 111111 here, so only the HMAC binding can tell them apart."""
    monkeypatch.setattr("app.domain.chama.generate_code", lambda: "111111")
    chama, admins, payee = _setup(db, admins=4)
    first = _request(db, chama, admins[0], payee, amount=1_000_000)
    second = _request(db, chama, admins[0], payee, amount=1_000_000)
    _code(db, chama, first, admins[1], sms)
    # admin 2 holds a live code for the second request only; admin 1's code for the first
    # request does not open it
    _code(db, chama, second, admins[2], sms)
    stored = {o.admin_user_id: o.code_hmac for o in db.scalars(select(ChamaOtp))}
    assert stored[admins[1].id] != stored[admins[2].id]  # same code, different HMACs
    with pytest.raises(chama_service.InvalidCode):  # no live code for admin 2 on request 1
        _decide(db, chama, first, admins[2], "111111")
    with pytest.raises(chama_service.InvalidCode):  # no live code for admin 1 on request 2
        _decide(db, chama, second, admins[1], "111111")
    _decide(db, chama, first, admins[1], "111111")  # the right request and admin
    _decide(db, chama, second, admins[2], "111111")


def test_code_cannot_be_reused(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db, admins=4)
    request = _request(db, chama, admins[0], payee)
    code = _code(db, chama, request, admins[1], sms)
    _decide(db, chama, request, admins[1], code)
    with pytest.raises(chama_service.AlreadyDecided):
        _decide(db, chama, request, admins[1], code)


# ---- US3: decisions and execution ----------------------------------------------------------


def test_quorum_executes_one_payout(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    request = _approve(db, chama, request, admins[1], sms)
    assert request.status == "pending"
    assert _figures(db, chama) == (POOL, 8_000_000, 2_000_000)
    request = _approve(db, chama, request, admins[2], sms)
    assert request.status == "executed"
    assert request.close_reason == "quorum_reached"
    entry = db.get(JournalEntry, request.journal_entry_id)
    assert entry.source_type == "chama_disbursement"
    assert entry.source_ref == f"disb:{request.id}"
    lines = {(p.account.code, p.side, p.amount) for p in entry.postings}
    db.refresh(payee)
    assert lines == {
        (chama.pool_account.code, "D", 8_000_000),
        (f"2400-{payee.id.hex[:12]}", "C", 8_000_000),
    }
    assert _figures(db, chama) == (2_000_000, 0, 2_000_000)
    assert chama_service.total_disbursed(db, chama.id) == 8_000_000
    assert len(_audits(db, "chama.request_approved")) == 2
    (executed,) = _audits(db, "chama.request_executed")
    assert executed.details["entry_no"] == entry.entry_no
    assert trial_balance_ok(db)


def test_requester_and_double_decisions_refused(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db, admins=4)
    request = _request(db, chama, admins[0], payee)
    with pytest.raises(chama_service.RequesterCannotDecide):
        _decide(db, chama, request, admins[0], "123456")
    _approve(db, chama, request, admins[1], sms)
    with pytest.raises(chama_service.AlreadyDecided):
        chama_service.issue_otp(
            db, chama_id=chama.id, request_id=request.id, admin=admins[1], sms=sms
        )


def test_execution_rechecks_payee(db: Session, sms: MockSmsSender) -> None:
    """A payee revoked mid-flight: revocation cancels the pending request (FR-018)."""
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    _approve(db, chama, request, admins[1], sms)
    _, cancelled = chama_service.revoke_payee(
        db, payee_id=payee.id, reason="Fraud report", actor_type="operator", actor_id=None
    )
    assert cancelled == 1
    db.refresh(request)
    assert (request.status, request.close_reason) == ("cancelled", "payee_revoked")
    with pytest.raises(chama_service.RequestNotPending):
        _approve(db, chama, request, admins[2], sms)
    assert _figures(db, chama) == (POOL, 0, POOL)


# ---- US3: API ------------------------------------------------------------------------------


def test_api_flow(client: TestClient, db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    a0, a1, a2 = (headers_for(client, a) for a in admins)
    base = f"/chama/{chama.id}/requests"
    body = {"payee_id": str(payee.id), "amount": 8_000_000, "purpose": "Deposit on 20 acres"}
    r = client.post(base, json=body, headers=a0)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["my_role"] == "requester"
    assert r.json()["eligible_admins"] == 2

    r = client.post(base, json={**body, "amount": 2_000_001}, headers=a1)
    assert r.status_code == 409
    assert r.json() == {
        "detail": "Amount exceeds the available balance",
        "available": {"amount": 2_000_000, "currency": "TZS"},
    }
    r = client.post(base, json={**body, "amount": 1.5}, headers=a1)
    assert r.status_code == 422

    r = client.post(f"{base}/{rid}/otp", headers=a0)
    assert (r.status_code, r.json()["detail"]) == (
        403,
        "You created this request; other admins must approve it",
    )
    r = client.post(f"{base}/{rid}/otp", headers=a1)
    assert r.status_code == 202
    assert r.json()["sent_to"].startswith("•••• ")
    code = last_code(sms, admins[1])
    r = client.post(f"{base}/{rid}/approve", json={"code": _wrong(code)}, headers=a1)
    assert r.status_code == 400
    assert r.json() == {"detail": "Invalid or expired code", "attempts_left": 4}
    r = client.post(f"{base}/{rid}/approve", json={"code": "12ab56"}, headers=a1)
    assert r.status_code == 422
    r = client.post(f"{base}/{rid}/approve", json={"code": code}, headers=a1)
    assert r.status_code == 200, r.text
    assert (r.json()["approvals"], r.json()["my_role"]) == (1, "decided")

    client.post(f"{base}/{rid}/otp", headers=a2)
    r = client.post(f"{base}/{rid}/approve", json={"code": last_code(sms, admins[2])}, headers=a2)
    assert r.status_code == 200
    out = r.json()
    assert (out["status"], out["close_reason"], out["approvals"]) == (
        "executed",
        "quorum_reached",
        2,
    )
    assert out["entry_no"] is not None
    r = client.post(f"{base}/{rid}/approve", json={"code": "123456"}, headers=a2)
    assert r.status_code == 409

    detail = client.get(f"/chama/{chama.id}", headers=a0).json()
    assert detail["pool_balance"]["amount"] == 2_000_000
    assert detail["total_disbursed"]["amount"] == 8_000_000


def test_api_non_admin_refused(client: TestClient, db: Session) -> None:
    chama, admins, payee = _setup(db)
    member = make_chama_member(db, chama, "0713000999", "Juma Ali")[0]
    body = {"payee_id": str(payee.id), "amount": 1, "purpose": "Survey"}
    r = client.post(f"/chama/{chama.id}/requests", json=body, headers=headers_for(client, member))
    assert r.status_code == 403
    tenant = make_tenant(db, "0712000999")
    r = client.post(f"/chama/{chama.id}/requests", json=body, headers=headers_for(client, tenant))
    assert r.status_code == 404
    assert admins


def test_dev_outbox(client: TestClient, db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    _code(db, chama, request, admins[1], sms)
    mine = client.get("/chama/dev/sms-outbox", headers=headers_for(client, admins[1])).json()
    assert len(mine) == 1
    assert "code " in mine[0]["message"]
    others = client.get("/chama/dev/sms-outbox", headers=headers_for(client, admins[2])).json()
    assert others == []


# ---- US3: races (separate connections, real commits) ---------------------------------------


def _threads(engine: Engine, jobs) -> tuple[list, list[BaseException]]:
    barrier = threading.Barrier(len(jobs))
    results: list = []
    errors: list[BaseException] = []

    def run(job) -> None:
        try:
            with Session(engine, expire_on_commit=False) as s:
                barrier.wait(timeout=10)
                results.append(job(s))
        except BaseException as exc:  # noqa: BLE001 - surfaced to the test
            errors.append(exc)

    threads = [threading.Thread(target=run, args=(j,)) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return results, errors


def test_concurrent_final_approvals_execute_once() -> None:
    """2-of-4: one approval in, two admins approve at once; either would complete (SC-003)."""
    sms = MockSmsSender()
    with scratch_database() as (engine, _):
        with Session(engine, expire_on_commit=False) as db:
            chama, admins, payee = _setup(db, admins=4)
            request = _request(db, chama, admins[0], payee)
            _approve(db, chama, request, admins[1], sms)
            codes = {a.id: _code(db, chama, request, a, sms) for a in admins[2:]}

        def approve(admin):
            return lambda s: chama_service.decide(
                s,
                chama_id=chama.id,
                request_id=request.id,
                admin=admin,
                decision="approve",
                code=codes[admin.id],
            )

        results, errors = _threads(engine, [approve(a) for a in admins[2:]])
        assert len(results) == 1
        assert len(errors) == 1
        assert isinstance(errors[0], chama_service.RequestNotPending)
        with Session(engine) as db:
            entries = db.scalar(
                select(func.count()).where(JournalEntry.source_ref == f"disb:{request.id}")
            )
            assert entries == 1
            fresh = db.get(DisbursementRequest, request.id)
            assert fresh.status == "executed"
            assert chama_service.pool_balance(db, chama) == POOL - 8_000_000
            assert trial_balance_ok(db)


def test_concurrent_requests_cannot_overdraw() -> None:
    with scratch_database() as (engine, _):
        with Session(engine, expire_on_commit=False) as db:
            chama, admins, payee = _setup(db)

        def ask(admin):
            return lambda s: _request(s, chama, admin, payee, amount=6_000_000)

        results, errors = _threads(engine, [ask(admins[0]), ask(admins[1])])
        assert len(results) == 1
        assert len(errors) == 1
        assert isinstance(errors[0], chama_service.InsufficientAvailable)
        assert errors[0].available == 4_000_000
        with Session(engine) as db:
            assert chama_service.reserved(db, chama) == 6_000_000


# ---- US4: rejection, expiry and cancellation -----------------------------------------------


def test_single_rejection_closes_two_of_three(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    request = _reject(db, chama, request, admins[1], sms)
    assert (request.status, request.close_reason) == ("rejected", "quorum_unreachable")
    assert request.journal_entry_id is None
    assert _figures(db, chama) == (POOL, 0, POOL)
    (audit,) = _audits(db, "chama.request_rejected")
    assert audit.details["reason"] == "Invoice does not match survey"
    assert audit.details["outcome"] == "reject"


def test_two_of_four_needs_two_rejections(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db, admins=4)
    request = _request(db, chama, admins[0], payee)
    request = _reject(db, chama, request, admins[1], sms)
    assert request.status == "pending"
    request = _reject(db, chama, request, admins[2], sms)
    assert request.status == "rejected"


def test_reject_needs_reason(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    code = _code(db, chama, request, admins[1], sms)
    with pytest.raises(ChamaRuleError, match="Reason"):
        _decide(db, chama, request, admins[1], code, "reject", reason="no")


def test_overdue_request_expires(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    later = request.created_at + timedelta(days=7, seconds=1)
    assert chama_service.effective_status(request, later).value == "expired"
    assert chama_service.available(db, chama, later) == POOL
    with pytest.raises(chama_service.RequestNotPending):
        chama_service.issue_otp(
            db, chama_id=chama.id, request_id=request.id, admin=admins[1], sms=sms, now=later
        )
    db.refresh(request)
    assert (request.status, request.close_reason) == ("expired", "expired")
    assert len(_audits(db, "chama.request_expired")) == 1


def test_deciding_overdue_request_refused(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    code = _code(db, chama, request, admins[1], sms)
    later = request.created_at + timedelta(days=7, seconds=1)
    with pytest.raises(chama_service.RequestNotPending):
        _decide(db, chama, request, admins[1], code, now=later)


def test_expire_requests_command(db: Session) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    assert chama_service.expire_requests(db) == 0
    later = request.expires_at + timedelta(seconds=1)
    assert chama_service.expire_requests(db, later) == 1
    assert chama_service.expire_requests(db, later) == 0
    db.refresh(request)
    assert request.status == "expired"


def test_api_get_shows_expired_without_writing(client: TestClient, db: Session) -> None:
    chama, admins, payee = _setup(db)
    old = datetime.now(UTC) - timedelta(days=8)
    rid = db.execute(
        text(
            "INSERT INTO chama_disbursement_requests (chama_id, payee_id, amount, purpose,"
            " requested_by_id, created_at, expires_at) VALUES (:c, :p, 3000000, 'Old fee',"
            " :u, :t, :t + interval '7 days') RETURNING id"
        ),
        {"c": chama.id, "p": payee.id, "u": admins[0].id, "t": old},
    ).scalar_one()
    db.commit()
    audits_before = db.scalar(select(func.count()).select_from(AuditLog))
    detail = client.get(f"/chama/{chama.id}", headers=headers_for(client, admins[1])).json()
    (row,) = detail["requests"]
    assert row["status"] == "expired"
    assert detail["available"]["amount"] == POOL
    assert db.scalar(select(func.count()).select_from(AuditLog)) == audits_before
    assert db.get(DisbursementRequest, rid).status == "pending"  # a GET never writes
    # the next write on the Chama persists it
    _request(db, chama, admins[1], payee, amount=1_000)
    db.expire_all()
    assert db.get(DisbursementRequest, rid).status == "expired"


def test_requester_cancels(db: Session, client: TestClient) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    url = f"/chama/{chama.id}/requests/{request.id}/cancel"
    r = client.post(url, headers=headers_for(client, admins[1]))
    assert (r.status_code, r.json()["detail"]) == (
        403,
        "Only the requester can cancel this request",
    )
    r = client.post(url, headers=headers_for(client, admins[0]))
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["close_reason"]) == ("cancelled", "requester_cancelled")
    assert _figures(db, chama) == (POOL, 0, POOL)
    r = client.post(url, headers=headers_for(client, admins[0]))
    assert (r.status_code, r.json()["detail"]) == (409, "Request is not pending")


def test_admin_removal_cancels_unpassable_and_requesters_requests(
    db: Session, sms: MockSmsSender
) -> None:
    chama, admins, payee = _setup(db, admins=4)  # 2 of 4
    by_removed = _request(db, chama, admins[3], payee, amount=1_000_000)
    blocked = _request(db, chama, admins[0], payee, amount=1_000_000)
    _reject(db, chama, blocked, admins[1], sms)  # eligible 3, 1 rejection: still pending
    alive = _request(db, chama, admins[1], payee, amount=1_000_000)
    chama_service.remove_admin(
        db, chama_id=chama.id, user_id=admins[3].id, actor_type="operator", actor_id=None
    )
    for r in (by_removed, blocked, alive):
        db.refresh(r)
    # the removed admin's own request, and the one that can no longer reach 2 approvals
    assert (by_removed.status, by_removed.close_reason) == ("cancelled", "admin_removed")
    assert (blocked.status, blocked.close_reason) == ("cancelled", "admin_removed")
    assert alive.status == "pending"  # eligible 2 (admins 0, 2), no rejections
    assert len(_audits(db, "chama.request_cancelled")) == 2


def test_terminal_requests_refuse_decisions(db: Session, sms: MockSmsSender) -> None:
    chama, admins, payee = _setup(db)
    request = _request(db, chama, admins[0], payee)
    _reject(db, chama, request, admins[1], sms)
    with pytest.raises(chama_service.RequestNotPending):
        _approve(db, chama, request, admins[2], sms)
