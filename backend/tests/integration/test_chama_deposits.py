"""US2: members deposit into the Chama pool with their own control number (FR-006 - FR-008)."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditLog, JournalEntry, RtoSplit, SuspenseAllocation
from app.models.chama import ChamaDeposit
from app.services import chama as chama_service
from app.services import payments as payments_service
from tests.conftest import (
    admin_headers,
    fund_chama,
    make_chama,
    make_chama_member,
    make_tenant,
    mock_payload,
    signed_webhook,
    trial_balance_ok,
)


def _lines(db: Session, entry_no: int) -> set[tuple[str, str, int]]:
    entry = db.scalars(select(JournalEntry).where(JournalEntry.entry_no == entry_no)).one()
    return {(p.account.code, p.side, p.amount) for p in entry.postings}


def _deposits(db: Session, chama_id) -> list[ChamaDeposit]:
    return list(db.scalars(select(ChamaDeposit).where(ChamaDeposit.chama_id == chama_id)))


def test_matched_payment_credits_pool_and_member(client: TestClient, db: Session) -> None:
    chama, _ = make_chama(db)
    member, control = make_chama_member(db, chama, "0713000201")
    r = fund_chama(client, control.number, 500_000, "MM-C1")
    assert r["outcome"] == "matched"
    pool = chama.pool_account.code
    assert _lines(db, r["entry_no"]) == {("1100", "D", 500_000), (pool, "C", 500_000)}
    (deposit,) = _deposits(db, chama.id)
    assert (deposit.member_user_id, deposit.amount, deposit.via) == (member.id, 500_000, "receipt")
    assert chama_service.pool_balance(db, chama) == 500_000
    assert chama_service.contributions(db, chama.id) == {member.id: 500_000}
    assert db.scalar(select(func.count()).select_from(RtoSplit)) == 0  # no RTO split
    (audit,) = db.scalars(select(AuditLog).where(AuditLog.action == "chama.deposit_recorded"))
    assert audit.details["amount"] == 500_000
    assert audit.details["member_user_id"] == str(member.id)


def test_replay_changes_nothing(client: TestClient, db: Session) -> None:
    chama, _ = make_chama(db)
    _, control = make_chama_member(db, chama, "0713000201")
    fund_chama(client, control.number, 500_000, "MM-C1")
    again = signed_webhook(
        client, mock_payload(transaction_id="MM-C1", reference=control.number, amount=500_000)
    )
    assert again.status_code == 200
    assert again.json()["duplicate"] is True
    assert len(_deposits(db, chama.id)) == 1
    assert chama_service.pool_balance(db, chama) == 500_000


def test_bad_signature_records_nothing(client: TestClient, db: Session) -> None:
    chama, _ = make_chama(db)
    _, control = make_chama_member(db, chama, "0713000201")
    r = signed_webhook(
        client,
        mock_payload(transaction_id="MM-BAD", reference=control.number, amount=500_000),
        signature="0" * 64,
    )
    assert r.status_code == 401
    assert _deposits(db, chama.id) == []
    assert chama_service.pool_balance(db, chama) == 0


def test_member_of_two_chamas_credits_only_the_referenced_one(
    client: TestClient, db: Session
) -> None:
    a, _ = make_chama(db, name="Kibaha Land Group")
    b, _ = make_chama(db, name="Bagamoyo Plots", seed=1)
    member, control_a = make_chama_member(db, a, "0713000201")
    _, control_b = chama_service.add_member(
        db, chama_id=b.id, user=member, actor_type="operator", actor_id=None
    )
    fund_chama(client, control_b.number, 300_000, "MM-B1")
    assert chama_service.pool_balance(db, a) == 0
    assert chama_service.pool_balance(db, b) == 300_000
    assert _deposits(db, a.id) == []
    assert control_a.number != control_b.number


def test_removed_members_number_goes_to_suspense(client: TestClient, db: Session) -> None:
    chama, _ = make_chama(db)
    member, control = make_chama_member(db, chama, "0713000201")
    fund_chama(client, control.number, 100_000, "MM-C1")
    chama_service.remove_member(
        db, chama_id=chama.id, user_id=member.id, actor_type="operator", actor_id=None
    )
    r = fund_chama(client, control.number, 200_000, "MM-C2")
    assert r["outcome"] == "suspense"
    assert chama_service.pool_balance(db, chama) == 100_000
    # the earlier deposit stays attributed to the removed member
    assert chama_service.contributions(db, chama.id) == {member.id: 100_000}


def _suspense(client: TestClient, txn: str = "MM-S1", amount: int = 80_000) -> str:
    r = signed_webhook(client, mock_payload(transaction_id=txn, reference="x", amount=amount))
    assert r.json()["outcome"] == "suspense"
    return r.json()["event_id"]


def _allocate(client: TestClient, headers, event_id: str, chama_id, user_id, note="Typo"):
    return client.post(
        f"/payments/events/{event_id}/allocate-chama",
        json={"chama_id": str(chama_id), "user_id": str(user_id), "note": note},
        headers=headers,
    )


def test_allocate_suspense_to_chama_member(client: TestClient, db: Session) -> None:
    headers = admin_headers(client, db)
    chama, _ = make_chama(db)
    member, _ = make_chama_member(db, chama, "0713000201")
    event_id = _suspense(client)
    r = _allocate(client, headers, event_id, chama.id, member.id, "Payer used the wrong number")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "allocated"
    (allocation,) = db.scalars(select(SuspenseAllocation))
    assert allocation.chama_id == chama.id
    assert allocation.tenant_user_id == member.id
    entry = db.get(JournalEntry, allocation.journal_entry_id)
    assert entry.source_ref == f"alloc:{event_id}"
    assert _lines(db, entry.entry_no) == {
        ("2900", "D", 80_000),
        (chama.pool_account.code, "C", 80_000),
    }
    (deposit,) = _deposits(db, chama.id)
    assert (deposit.via, deposit.amount, deposit.member_user_id) == (
        "allocation",
        80_000,
        member.id,
    )
    assert db.scalar(select(func.count()).where(AuditLog.action == "chama.deposit_allocated")) == 1


def test_double_allocation_refused_either_way(client: TestClient, db: Session) -> None:
    headers = admin_headers(client, db)
    chama, _ = make_chama(db)
    member, _ = make_chama_member(db, chama, "0713000201")
    tenant = make_tenant(db, "0712345123")
    payments_service.issue_control_number(db, tenant=tenant, actor_type="operator", actor_id=None)

    event_id = _suspense(client)
    assert _allocate(client, headers, event_id, chama.id, member.id).status_code == 200
    r = _allocate(client, headers, event_id, chama.id, member.id)
    assert (r.status_code, r.json()["detail"]) == (409, "Payment already allocated")
    r = client.post(
        f"/payments/events/{event_id}/allocate",
        json={"tenant_phone": "0712345123", "note": "Again"},
        headers=headers,
    )
    assert r.status_code == 409

    # and a tenant allocation blocks a later Chama allocation
    other = _suspense(client, "MM-S2")
    r = client.post(
        f"/payments/events/{other}/allocate",
        json={"tenant_phone": "0712345123", "note": "Tenant"},
        headers=headers,
    )
    assert r.status_code == 201
    r = _allocate(client, headers, other, chama.id, member.id)
    assert (r.status_code, r.json()["detail"]) == (409, "Payment already allocated")


def test_allocate_refusals(client: TestClient, db: Session) -> None:
    headers = admin_headers(client, db)
    chama, admins = make_chama(db)
    member, control = make_chama_member(db, chama, "0713000201")
    event_id = _suspense(client)
    r = _allocate(client, headers, event_id, chama.id, admins[0].id)
    assert (r.status_code, r.json()["detail"]) == (404, "Not a member of this Chama")
    r = _allocate(client, headers, event_id, member.id, member.id)
    assert (r.status_code, r.json()["detail"]) == (404, "Chama not found")
    r = _allocate(client, headers, event_id, chama.id, member.id, note="x")
    assert r.status_code == 422
    matched = fund_chama(client, control.number, 10_000, "MM-M1")
    r = _allocate(client, headers, matched["event_id"], chama.id, member.id)
    assert (r.status_code, r.json()["detail"]) == (409, "Only suspense payments can be allocated")
    unauthenticated = {"Authorization": "Bearer nope"}
    assert _allocate(client, unauthenticated, event_id, chama.id, member.id).status_code == 401


def test_pool_balance_equals_sum_of_deposits(client: TestClient, db: Session) -> None:
    headers = admin_headers(client, db)
    chama, _ = make_chama(db)
    m1, c1 = make_chama_member(db, chama, "0713000201", "Mwajuma Said")
    m2, c2 = make_chama_member(db, chama, "0713000202", "Juma Ali")
    for i, (control, amount) in enumerate(
        [(c1, 120_000), (c2, 75_000), (c1, 5_000), (c2, 1_000_000)]
    ):
        fund_chama(client, control.number, amount, f"MM-P{i}")
    event_id = _suspense(client, "MM-S9", 33_000)
    _allocate(client, headers, event_id, chama.id, m2.id)
    total = sum(d.amount for d in _deposits(db, chama.id))
    assert total == 1_233_000
    assert chama_service.pool_balance(db, chama) == total
    assert chama_service.contributions(db, chama.id) == {m1.id: 125_000, m2.id: 1_108_000}
    assert trial_balance_ok(db)


def test_simulate_names_the_chama(client: TestClient, db: Session) -> None:
    """The payments desk labels a Chama deposit by its Chama, not as a tenant match."""
    chama, _ = make_chama(db)
    _, control = make_chama_member(db, chama, "0713000201")
    tenant = make_tenant(db, "0712000201")
    tenant_control, _ = payments_service.issue_control_number(
        db, tenant=tenant, actor_type="operator", actor_id=None
    )
    tenant_number = tenant_control.number
    headers = admin_headers(client, db)
    out = []
    for number, txn in ((control.number, "CH-N1"), (tenant_number, "CH-N2")):
        body = {"control_number": number, "amount": 100_000, "transaction_id": txn}
        r = client.post("/payments/simulate", json=body, headers=headers)
        assert r.status_code == 200, r.text
        out.append(r.json())
    assert (out[0]["outcome"], out[0]["chama_name"]) == ("matched", "Kibaha Land Group")
    assert (out[1]["outcome"], out[1]["chama_name"]) == ("matched", None)
