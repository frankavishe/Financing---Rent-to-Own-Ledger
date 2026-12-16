"""US6: role-appropriate views computed from the ledger (FR-019 - FR-023, SC-004, SC-006)."""

import logging
import random
import re
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.sms import MockSmsSender
from app.cli import main
from app.models import AuditLog
from app.services import chama as chama_service
from tests.conftest import (
    admin_headers,
    fund_chama,
    headers_for,
    last_code,
    make_chama,
    make_chama_member,
    make_payee,
    make_tenant,
    trial_balance_ok,
)


def _flow(client: TestClient, db: Session, sms: MockSmsSender):
    """Two members with deposits, one executed and one pending request."""
    chama, admins = make_chama(db)
    m1, c1 = make_chama_member(db, chama, "0713000201", "Mwajuma Said")
    m2, c2 = make_chama_member(db, chama, "0713000202", "Juma Ali")
    fund_chama(client, c1.number, 6_000_000, "MM-1")
    fund_chama(client, c2.number, 4_000_000, "MM-2")
    fund_chama(client, c1.number, 500_000, "MM-3")
    payee = make_payee(db)
    done = chama_service.create_request(
        db,
        chama_id=chama.id,
        admin=admins[0],
        payee_id=payee.id,
        amount=3_000_000,
        purpose="Survey and deposit",
    )
    for admin in admins[1:]:
        chama_service.issue_otp(db, chama_id=chama.id, request_id=done.id, admin=admin, sms=sms)
        chama_service.decide(
            db,
            chama_id=chama.id,
            request_id=done.id,
            admin=admin,
            decision="approve",
            code=last_code(sms, admin),
        )
    pending = chama_service.create_request(
        db,
        chama_id=chama.id,
        admin=admins[1],
        payee_id=payee.id,
        amount=1_000_000,
        purpose="Beacons",
    )
    chama_service.issue_otp(db, chama_id=chama.id, request_id=pending.id, admin=admins[0], sms=sms)
    return chama, admins, (m1, m2), payee, (done, pending)


def test_list_shows_only_callers_chamas(client: TestClient, db: Session, sms) -> None:
    chama, admins, (m1, _), _, _ = _flow(client, db, sms)
    other, _ = make_chama(db, name="Bagamoyo Plots", seed=1)
    names = lambda h: {c["name"] for c in client.get("/chama", headers=h).json()}  # noqa: E731
    assert names(headers_for(client, m1)) == {"Kibaha Land Group"}
    assert names(headers_for(client, admins[0])) == {"Kibaha Land Group"}
    assert names(admin_headers(client, db)) == {"Kibaha Land Group", "Bagamoyo Plots"}
    assert names(headers_for(client, make_tenant(db, "0712000300"))) == set()
    (summary,) = client.get("/chama", headers=headers_for(client, m1)).json()
    assert (summary["is_member"], summary["is_admin"]) == (True, False)
    assert summary["pool_balance"]["amount"] == 7_500_000
    assert summary["available"]["amount"] == 6_500_000
    assert other is not None


def test_member_detail(client: TestClient, db: Session, sms) -> None:
    chama, _, (m1, _), _, (done, pending) = _flow(client, db, sms)
    d = client.get(f"/chama/{chama.id}", headers=headers_for(client, m1)).json()
    assert d["pool_balance"]["amount"] == 7_500_000
    assert d["reserved"]["amount"] == 1_000_000
    assert d["available"]["amount"] == 6_500_000
    assert d["total_disbursed"]["amount"] == 3_000_000
    assert d["members"] is None
    mine = d["my_membership"]
    assert mine["contribution"]["amount"] == 6_500_000
    assert [x["amount"]["amount"] for x in mine["deposits"]] == [500_000, 6_000_000]
    assert {x["provider_txn_id"] for x in mine["deposits"]} == {"MM-1", "MM-3"}
    assert len(mine["control_number"]) == 12
    by_id = {r["id"]: r for r in d["requests"]}
    assert by_id[str(done.id)]["status"] == "executed"
    assert by_id[str(done.id)]["approvals"] == 2
    assert by_id[str(pending.id)]["approvals"] == 0
    assert all(r["my_role"] == "none" for r in d["requests"])
    assert [r["id"] for r in d["requests"]] == [str(pending.id), str(done.id)]  # newest first


def test_admin_detail_shows_member_totals(client: TestClient, db: Session, sms) -> None:
    chama, admins, (m1, m2), _, (done, pending) = _flow(client, db, sms)
    d = client.get(f"/chama/{chama.id}", headers=headers_for(client, admins[0])).json()
    totals = {m["name"]: m["contribution"]["amount"] for m in d["members"]}
    assert totals == {"Mwajuma Said": 6_500_000, "Juma Ali": 4_000_000}
    assert d["my_membership"] is None
    roles = {r["id"]: r["my_role"] for r in d["requests"]}
    assert roles == {str(done.id): "requester", str(pending.id): "can_decide"}
    d = client.get(f"/chama/{chama.id}", headers=headers_for(client, admins[1])).json()
    assert {r["id"]: r["my_role"] for r in d["requests"]} == {
        str(done.id): "decided",
        str(pending.id): "requester",
    }
    platform = client.get(f"/chama/{chama.id}", headers=admin_headers(client, db)).json()
    assert len(platform["members"]) == 2
    assert m1 and m2


def test_non_member_gets_404(client: TestClient, db: Session, sms) -> None:
    chama, *_ = _flow(client, db, sms)
    other, other_admins = make_chama(db, name="Bagamoyo Plots", seed=1)
    for person in (make_tenant(db, "0712000300"), other_admins[0]):
        r = client.get(f"/chama/{chama.id}", headers=headers_for(client, person))
        assert (r.status_code, r.json()["detail"]) == (404, "Chama not found")
    assert other is not None


def test_pool_invariant_randomized(client: TestClient, db: Session, sms) -> None:
    """SC-004: pool = Σ deposits − Σ executed, through deposits, payouts, rejections, expiry."""
    rng = random.Random(7)  # noqa: S311 - test data
    chama, admins = make_chama(db, admins=4, quorum=2)
    controls = [make_chama_member(db, chama, f"071300030{i}", f"Member{i} X")[1] for i in range(3)]
    payee = make_payee(db)
    txn = 0
    for step in range(25):
        action = rng.choice(["deposit", "deposit", "payout", "reject", "expire"])
        if action == "deposit":
            txn += 1
            fund_chama(client, rng.choice(controls).number, rng.randint(1, 900_000), f"R-{txn}")
            continue
        free = chama_service.available(db, chama)
        if free == 0:
            continue
        requester, *others = rng.sample(admins, 4)
        request = chama_service.create_request(
            db,
            chama_id=chama.id,
            admin=requester,
            payee_id=payee.id,
            amount=rng.randint(1, free),
            purpose=f"Step {step}",
        )
        if action == "expire":
            chama_service.expire_requests(db, request.expires_at + timedelta(seconds=1))
            continue
        voters = others[:2]
        for voter in voters:
            chama_service.issue_otp(
                db, chama_id=chama.id, request_id=request.id, admin=voter, sms=sms
            )
            chama_service.decide(
                db,
                chama_id=chama.id,
                request_id=request.id,
                admin=voter,
                decision="approve" if action == "payout" else "reject",
                code=last_code(sms, voter),
                reason=None if action == "payout" else "Not agreed",
            )
        db.refresh(request)
        assert request.status == ("executed" if action == "payout" else "rejected")

        deposits = sum(chama_service.contributions(db, chama.id).values())
        executed = chama_service.total_disbursed(db, chama.id)
        assert chama_service.pool_balance(db, chama) == deposits - executed
        assert chama_service.pool_balance(db, chama) >= 0
    assert trial_balance_ok(db)


PHONE = re.compile(r"(?:\+?255|0)[67]\d{8}")


def test_no_phones_destinations_or_codes_anywhere(
    client: TestClient, db: Session, sms, capsys, caplog
) -> None:
    """SC-006: after a full flow, no response, audit, log or CLI output carries a phone
    number, a payee destination or an issued code (the dev outbox aside)."""
    caplog.set_level(logging.DEBUG)
    chama, admins, members, payee, _ = _flow(client, db, sms)
    codes = {re.search(r"code (\d{6})", m.message).group(1) for m in sms.messages()}
    secrets = {u.phone_e164 for u in (*admins, *members)} | {payee.destination}
    secrets |= {s[-9:] for s in set(secrets)} | {"0" + s[-9:] for s in set(secrets)}

    bodies = []
    for person in (*admins, *members):
        h = headers_for(client, person)
        bodies.append(client.get("/chama", headers=h).text)
        bodies.append(client.get(f"/chama/{chama.id}", headers=h).text)
    bodies.append(
        client.get("/payees?status=verified", headers=headers_for(client, admins[0])).text
    )
    platform = admin_headers(client, db)
    bodies.append(client.get(f"/chama/{chama.id}", headers=platform).text)

    def run(*argv: str) -> None:
        main(list(argv), session_factory=lambda: db)

    run("chama", "list-requests", "--chama", str(chama.id))
    run("chama", "add-member", "--chama", str(chama.id), "--phone", "0713000201")  # refused
    run("chama", "expire-requests")
    out = capsys.readouterr()
    bodies += [out.out, out.err]

    audits = [
        str(a.details)
        for a in db.scalars(
            select(AuditLog).where(
                AuditLog.action.like("chama.%") | AuditLog.action.like("payees.%")
            )
        )
    ]
    assert len(audits) > 10
    logs = caplog.text
    for text in [*bodies, *audits, logs]:
        for secret in secrets:
            assert secret not in text, (secret, text[:200])
        for code in codes:  # whole numbers only: 6 digits can occur inside ids and amounts
            assert not re.search(rf"(?<![0-9A-Za-z]){code}(?![0-9A-Za-z])", text), code
    for text in bodies + audits:
        assert not PHONE.search(text), text[:300]
    # the payee's destination does reach the platform admin's registry view, by design
    assert payee.destination in client.get("/payees", headers=platform).text
