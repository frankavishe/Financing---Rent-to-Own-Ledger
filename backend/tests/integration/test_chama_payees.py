"""US5: platform admins maintain the verified payee registry; destinations stay masked."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.payments import get_mock_provider
from app.domain.chama import ChamaRuleError
from app.models import AuditLog
from app.services import chama as chama_service
from app.services import ledger as ledger_service
from app.services import payments as payments_service
from tests.conftest import (
    admin_headers,
    headers_for,
    make_chama,
    make_chama_member,
    make_payee,
    make_tenant,
)

DESTINATION = "0713000123"


def _add(client: TestClient, headers, **over):
    body = {
        "name": "Mzee Salum Land Sales",
        "kind": "land_seller",
        "destination_kind": "mobile_money",
        "destination": DESTINATION,
    }
    body.update(over)
    return client.post("/payees", json=body, headers=headers)


def test_add_payee_unverified_and_masked(client: TestClient, db: Session) -> None:
    headers = admin_headers(client, db)
    r = _add(client, headers)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["status"] == "unverified"
    assert out["destination_masked"] == "•••• 123"
    assert out["destination"] == "+255713000123"  # platform admins see it
    payee = chama_service.get_payee(db, out["id"])
    assert payee.destination == "+255713000123"


@pytest.mark.parametrize(
    "over",
    [
        {"destination": "12345"},
        {"destination_kind": "bank_account", "destination": "12-34"},
        {"destination_kind": "cash"},
        {"kind": "broker"},
        {"name": "ab"},
    ],
)
def test_invalid_payee_refused(client: TestClient, db: Session, over) -> None:
    assert _add(client, admin_headers(client, db), **over).status_code == 422


def test_verify_creates_payable_once(client: TestClient, db: Session) -> None:
    headers = admin_headers(client, db)
    pid = _add(client, headers).json()["id"]
    r = client.post(f"/payees/{pid}/verify", headers=headers)
    assert r.status_code == 200
    assert r.json()["status"] == "verified"
    payee = chama_service.get_payee(db, pid)
    account = ledger_service.get_account(db, payee.payable_account_id)
    assert account.code == f"2400-{payee.id.hex[:12]}"
    assert account.type == "liability"
    assert client.post(f"/payees/{pid}/verify", headers=headers).status_code == 200
    db.refresh(payee)
    assert payee.payable_account_id == account.id
    assert len(list(db.scalars(select(AuditLog).where(AuditLog.action == "payees.verified")))) == 1


def test_request_lifecycle_follows_payee_status(client: TestClient, db: Session) -> None:
    """The quickstart path: refused while unverified, allowed once verified, and revocation
    cancels the pending request (US5 independent test)."""
    headers = admin_headers(client, db)
    chama, admins = make_chama(db)
    _, control = make_chama_member(db, chama, "0713000201")
    payments_service.simulate(
        db, get_mock_provider(), enabled=True, control_number=control.number, amount=1_000_000
    )
    pid = _add(client, headers).json()["id"]
    admin = headers_for(client, admins[0])
    body = {"payee_id": pid, "amount": 400_000, "purpose": "Survey of plot 7"}
    r = client.post(f"/chama/{chama.id}/requests", json=body, headers=admin)
    assert (r.status_code, r.json()["detail"]) == (409, "Payee is not verified")
    client.post(f"/payees/{pid}/verify", headers=headers)
    r = client.post(f"/chama/{chama.id}/requests", json=body, headers=admin)
    assert r.status_code == 201
    rid = r.json()["id"]

    r = client.post(f"/payees/{pid}/revoke", json={"reason": "x"}, headers=headers)
    assert r.status_code == 422
    r = client.post(
        f"/payees/{pid}/revoke", json={"reason": "Bank account closed"}, headers=headers
    )
    assert r.status_code == 200
    assert r.json()["status"] == "revoked"
    detail = client.get(f"/chama/{chama.id}", headers=admin).json()
    (row,) = detail["requests"]
    assert (row["id"], row["status"], row["close_reason"]) == (rid, "cancelled", "payee_revoked")
    assert detail["available"]["amount"] == 1_000_000
    (audit,) = db.scalars(select(AuditLog).where(AuditLog.action == "payees.revoked"))
    assert audit.details["requests_cancelled"] == 1

    r = client.post(f"/payees/{pid}/verify", headers=headers)
    assert (r.status_code, r.json()["detail"]) == (409, "Payee is revoked")
    r = client.post(f"/payees/{pid}/revoke", json={"reason": "Again"}, headers=headers)
    assert (r.status_code, r.json()["detail"]) == (409, "Payee is not verified")


def test_revoke_requires_verified(db: Session) -> None:
    payee = make_payee(db, verified=False)
    with pytest.raises(chama_service.PayeeNotVerified):
        chama_service.revoke_payee(
            db, payee_id=payee.id, reason="Fraud", actor_type="operator", actor_id=None
        )
    with pytest.raises(ChamaRuleError):
        chama_service.revoke_payee(
            db, payee_id=payee.id, reason="", actor_type="operator", actor_id=None
        )


def test_registry_is_platform_admin_only(client: TestClient, db: Session) -> None:
    chama, admins = make_chama(db)
    member, _ = make_chama_member(db, chama, "0713000201")
    tenant = make_tenant(db, "0712000201")
    payee = make_payee(db, verified=False)
    for person in (admins[0], member, tenant):
        h = headers_for(client, person)
        assert _add(client, h).status_code == 403
        assert client.post(f"/payees/{payee.id}/verify", headers=h).status_code == 403
        assert (
            client.post(f"/payees/{payee.id}/revoke", json={"reason": "No"}, headers=h).status_code
            == 403
        )


def test_listing_masks_destinations_for_chama_admins(client: TestClient, db: Session) -> None:
    chama, admins = make_chama(db)
    make_payee(db, name="Verified Seller")
    make_payee(db, verified=False, name="New Surveyor", destination="0713000456", kind="surveyor")
    admin = headers_for(client, admins[0])
    r = client.get("/payees?status=verified", headers=admin)
    assert r.status_code == 200
    (row,) = r.json()
    assert row["name"] == "Verified Seller"
    assert "destination" not in row
    assert "713000123" not in r.text
    assert client.get("/payees", headers=admin).status_code == 403
    assert client.get("/payees?status=unverified", headers=admin).status_code == 403
    member = make_chama_member(db, chama, "0713000201")[0]
    member_headers = headers_for(client, member)
    assert client.get("/payees?status=verified", headers=member_headers).status_code == 403

    platform = admin_headers(client, db)
    rows = client.get("/payees", headers=platform).json()
    assert {r["name"] for r in rows} == {"Verified Seller", "New Surveyor"}
    assert all("destination" in r for r in rows)


def test_no_destination_in_audits(client: TestClient, db: Session) -> None:
    headers = admin_headers(client, db)
    pid = _add(client, headers).json()["id"]
    client.post(f"/payees/{pid}/verify", headers=headers)
    client.post(f"/payees/{pid}/revoke", json={"reason": "Closed"}, headers=headers)
    details = [
        str(a.details) for a in db.scalars(select(AuditLog).where(AuditLog.action.like("payees.%")))
    ]
    assert len(details) == 3
    assert all("713000123" not in d for d in details)
