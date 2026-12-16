"""Rent-to-own API: agreements (US1), tenant view (US3), landlord view (US4), admin desk (US5)."""

import logging
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.domain.rto import dar_date
from app.models import AuditLog, JournalEntry
from app.services import ledger as ledger_service
from tests.conftest import (
    admin_headers,
    bearer,
    issue_number,
    login_token,
    make_landlord,
    make_tenant,
    make_user,
    mock_payload,
    signed_webhook,
    simulate,
)

TENANT_PHONE = "0712345123"
TENANT2_PHONE = "0713000444"
LANDLORD_PHONE = "0754222333"
LANDLORD2_PHONE = "0755000999"
PHONE_DIGITS = ["712345123", "713000444", "754222333", "755000999", "754000111"]


@pytest.fixture
def admin(client: TestClient, db: Session) -> dict[str, str]:
    return admin_headers(client, db)


@pytest.fixture
def tenant(db: Session):
    return make_tenant(db, TENANT_PHONE)


@pytest.fixture
def landlord(db: Session):
    return make_landlord(db, LANDLORD_PHONE)


def _today() -> str:
    return dar_date(datetime.now(UTC)).isoformat()


def _body(**over) -> dict:
    body = {
        "tenant_phone": TENANT_PHONE,
        "landlord_phone": LANDLORD_PHONE,
        "property_label": "Kigamboni plot 12, house B",
        "purchase_price": 60_000_000,
        "monthly_rent": 200_000,
        "start_date": _today(),
    }
    body.update(over)
    return body


def _create(client: TestClient, admin, **over):
    return client.post("/rto/agreements", json=_body(**over), headers=admin)


def _headers(client: TestClient, phone: str) -> dict[str, str]:
    return bearer(login_token(client, phone))


def _audit(db: Session, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def _balance(db: Session, code: str) -> int:
    account = ledger_service.get_account_by_code(db, code)
    assert account is not None, code
    return ledger_service.balances_for(db, [account])[account.id]


# ---- US1: create ---------------------------------------------------------------------------


def test_admin_creates_agreement(client: TestClient, db: Session, admin, tenant, landlord) -> None:
    r = _create(client, admin)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["ownership_pct"] == "0.00"
    assert out["equity"] == {"amount": 0, "currency": "TZS"}
    assert out["remaining"]["amount"] == 60_000_000
    assert out["months_due"] == 1 and out["rent_owed_now"]["amount"] == 200_000
    assert out["tenant"] == {"user_id": str(tenant.id), "name": "Amina Juma"}
    assert out["splits"] == []
    assert out["escrow_account_code"] == f"2200-{out['id'].replace('-', '')[:12]}"
    assert out["rent_payable_account_code"] == f"2300-{landlord.id.hex[:12]}"

    escrow = ledger_service.get_account_by_code(db, out["escrow_account_code"])
    rent = ledger_service.get_account_by_code(db, out["rent_payable_account_code"])
    assert (escrow.type, escrow.owner_user_id) == ("liability", tenant.id)
    assert escrow.name == "Equity escrow – Kigamboni plot 12, house B"
    assert (rent.owner_user_id, rent.name) == (landlord.id, "Rent payable – Baraka")
    assert _balance(db, escrow.code) == 0

    [audit] = _audit(db, "rto.agreement_created")
    assert audit.actor_type == "user"
    assert audit.details["purchase_price"] == 60_000_000
    assert audit.details["escrow_account_code"] == escrow.code


def test_rent_payable_account_is_reused(client: TestClient, db: Session, admin, landlord) -> None:
    make_tenant(db, TENANT_PHONE)
    make_tenant(db, TENANT2_PHONE, "Neema Said")
    a = _create(client, admin).json()
    b = _create(client, admin, tenant_phone=TENANT2_PHONE, property_label="Kibaha unit 3").json()
    assert a["rent_payable_account_code"] == b["rent_payable_account_code"]
    assert a["escrow_account_code"] != b["escrow_account_code"]


def test_create_errors(client: TestClient, db: Session, admin, tenant, landlord) -> None:
    assert _create(client, admin).status_code == 201
    r = _create(client, admin)
    assert (r.status_code, r.json()["detail"]) == (409, "Tenant already has an active agreement")

    make_tenant(db, TENANT2_PHONE, "Neema Said")
    cases = [
        ({"tenant_phone": "0719999999"}, 404, "Tenant not found"),
        (
            {"tenant_phone": TENANT2_PHONE, "landlord_phone": "0719999999"},
            404,
            "Landlord not found",
        ),
        ({"tenant_phone": LANDLORD_PHONE, "landlord_phone": TENANT_PHONE}, 422, "not a tenant"),
        ({"tenant_phone": TENANT2_PHONE, "landlord_phone": TENANT_PHONE}, 422, "not a landlord"),
        (
            {"tenant_phone": TENANT2_PHONE, "landlord_phone": TENANT2_PHONE},
            422,
            "Tenant and landlord must differ",
        ),
        (
            {"tenant_phone": TENANT2_PHONE, "monthly_rent": 60_000_000},
            422,
            "Rent must be less than the purchase price",
        ),
    ]
    for over, code, detail in cases:
        r = _create(client, admin, **over)
        assert r.status_code == code, (over, r.text)
        assert detail in r.json()["detail"]

    for over in (
        {"purchase_price": 60_000_000.5},
        {"monthly_rent": "200000"},
        {"property_label": "ab"},
        {"tenant_phone": "12"},
    ):
        body = {"tenant_phone": TENANT2_PHONE, **over}
        assert _create(client, admin, **body).status_code == 422


def test_parties_cannot_create(client: TestClient, db: Session, tenant, landlord) -> None:
    for phone in (TENANT_PHONE, LANDLORD_PHONE):
        r = _create(client, _headers(client, phone))
        assert (r.status_code, r.json()["detail"]) == (403, "Forbidden")
    assert client.post("/rto/agreements", json=_body()).status_code == 401


# ---- US3: tenant view ----------------------------------------------------------------------


def test_tenant_sees_own_agreement(
    client: TestClient, db: Session, admin, tenant, landlord
) -> None:
    created = _create(client, admin).json()
    number = issue_number(db, tenant)
    simulate(client, number, 500_000, "MM-1")
    simulate(client, number, 100_000, "MM-2")

    r = client.get("/rto/agreements/me", headers=_headers(client, TENANT_PHONE))
    assert r.status_code == 200, r.text
    me = r.json()
    assert me["id"] == created["id"]
    assert me["equity"]["amount"] == 400_000
    assert me["remaining"]["amount"] == 59_600_000
    assert me["ownership_pct"] == "0.66"  # 400,000 / 60,000,000 = 0.666.. rounded down
    assert me["rent_applied"]["amount"] == 200_000
    assert (me["months_due"], me["rent_owed_now"]["amount"]) == (1, 0)
    assert me["unapplied_credit"]["amount"] == 0
    first, second = me["splits"][1], me["splits"][0]  # newest first
    assert first["provider_txn_id"] == "MM-1" and second["provider_txn_id"] == "MM-2"
    assert (first["rent"]["amount"], first["equity"]["amount"]) == (200_000, 300_000)
    assert (second["rent"]["amount"], second["equity"]["amount"]) == (0, 100_000)
    assert first["unapplied"]["amount"] == 0 and first["reversed"] is False
    assert first["kind"] == "payment"

    # The figures are the ledger's balances.
    assert _balance(db, me["escrow_account_code"]) == 400_000
    assert _balance(db, me["rent_payable_account_code"]) == 200_000


def test_no_agreement_is_404(client: TestClient, db: Session, tenant) -> None:
    r = client.get("/rto/agreements/me", headers=_headers(client, TENANT_PHONE))
    assert (r.status_code, r.json()["detail"]) == (404, "No rent-to-own agreement")


def test_agreement_visibility(client: TestClient, db: Session, admin, tenant, landlord) -> None:
    created = _create(client, admin).json()
    make_tenant(db, TENANT2_PHONE, "Neema Said")
    make_landlord(db, LANDLORD2_PHONE, "Other Landlord")
    url = f"/rto/agreements/{created['id']}"
    for phone in (TENANT_PHONE, LANDLORD_PHONE):
        assert client.get(url, headers=_headers(client, phone)).status_code == 200
    assert client.get(url, headers=admin).status_code == 200
    for phone in (TENANT2_PHONE, LANDLORD2_PHONE):
        r = client.get(url, headers=_headers(client, phone))
        assert (r.status_code, r.json()["detail"]) == (404, "Agreement not found")
    r = client.get("/rto/agreements/00000000-0000-0000-0000-000000000000", headers=admin)
    assert r.status_code == 404


# ---- US4: landlord view --------------------------------------------------------------------


def test_landlord_sees_only_own_agreements(
    client: TestClient, db: Session, admin, tenant, landlord
) -> None:
    make_tenant(db, TENANT2_PHONE, "Neema Said")
    other = make_landlord(db, LANDLORD2_PHONE, "Other Landlord")
    mine = _create(client, admin).json()
    _create(client, admin, tenant_phone=TENANT2_PHONE, landlord_phone=LANDLORD2_PHONE)

    r = client.get("/rto/landlord/agreements", headers=_headers(client, LANDLORD_PHONE))
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [a["id"] for a in items] == [mine["id"]]
    assert items[0]["tenant"]["name"] == "Amina Juma"
    for needle in PHONE_DIGITS:
        assert needle not in r.text

    r = client.get("/rto/landlord/agreements", headers=_headers(client, LANDLORD2_PHONE))
    assert [a["landlord"]["user_id"] for a in r.json()["items"]] == [str(other.id)]

    r = client.get("/rto/landlord/agreements", headers=_headers(client, TENANT_PHONE))
    assert r.status_code == 403


def test_landlord_list_puts_active_first(
    client: TestClient, db: Session, connection, admin, tenant, landlord
) -> None:
    first = _create(client, admin).json()
    connection.execute(
        text("UPDATE rto_agreements SET is_active = false WHERE id = :a"), {"a": first["id"]}
    )
    connection.execute(  # an agreement only ends with its memberships (phase 006)
        text(
            "UPDATE rto_co_buyers SET left_at = now(), left_reason = 'ended'"
            " WHERE agreement_id = :a"
        ),
        {"a": first["id"]},
    )
    second = _create(client, admin, property_label="Second home").json()
    r = client.get("/rto/landlord/agreements", headers=_headers(client, LANDLORD_PHONE))
    assert [a["id"] for a in r.json()["items"]] == [second["id"], first["id"]]


# ---- US5: admin desk and apply-credit -------------------------------------------------------


def test_list_agreements(client: TestClient, db: Session, admin, tenant, landlord) -> None:
    make_tenant(db, TENANT2_PHONE, "Neema Said")
    _create(client, admin)
    _create(client, admin, tenant_phone=TENANT2_PHONE, property_label="Kibaha unit 3")
    r = client.get("/rto/agreements?limit=1", headers=admin)
    assert r.status_code == 200
    page = r.json()
    assert (page["total"], page["limit"], page["offset"], len(page["items"])) == (2, 1, 0, 1)
    assert client.get("/rto/agreements?limit=0", headers=admin).status_code == 422
    r = client.get("/rto/agreements", headers=_headers(client, LANDLORD_PHONE))
    assert r.status_code == 403


def test_apply_unapplied_credit(client: TestClient, db: Session, admin, tenant, landlord) -> None:
    number = issue_number(db, tenant)
    simulate(client, number, 300_000, "MM-1")  # before any agreement: stays unapplied
    created = _create(client, admin, monthly_rent=100_000).json()
    assert created["unapplied_credit"]["amount"] == 300_000

    url = f"/rto/agreements/{created['id']}/apply-credit"
    r = client.post(url, headers=admin)
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["kind"] == "apply" and out["payment_event_id"] is None
    assert (out["rent"]["amount"], out["equity"]["amount"], out["unapplied"]["amount"]) == (
        100_000,
        200_000,
        0,
    )
    entry = ledger_service.get_entry_by_no(db, out["entry_no"])
    assert entry.source_type == "rto_split"
    assert entry.source_ref == f"apply:{created['id']}:1"
    [audit] = _audit(db, "rto.credit_applied")
    assert audit.details["rent"] == 100_000 and audit.details["equity"] == 200_000

    again = client.post(url, headers=admin)
    assert (again.status_code, again.json()["detail"]) == (409, "No unapplied credit")

    detail = client.get(f"/rto/agreements/{created['id']}", headers=admin).json()
    assert detail["unapplied_credit"]["amount"] == 0
    assert detail["equity"]["amount"] == 200_000


def test_apply_numbering_continues(
    client: TestClient, db: Session, admin, tenant, landlord
) -> None:
    number = issue_number(db, tenant)
    created = _create(client, admin, purchase_price=1_000_000, monthly_rent=100_000).json()
    simulate(client, number, 1_400_000, "MM-1")  # 100k rent, 1M equity, 300k unapplied
    url = f"/rto/agreements/{created['id']}/apply-credit"
    r = client.post(url, headers=admin)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "Nothing to apply: no rent owed and equity is full",
    )
    refs = db.scalars(
        select(JournalEntry.source_ref).where(JournalEntry.source_type == "rto_split")
    )
    assert all(not ref.startswith("apply:") for ref in refs)


def test_apply_errors(client: TestClient, db: Session, connection, admin, tenant, landlord) -> None:
    created = _create(client, admin).json()
    url = f"/rto/agreements/{created['id']}/apply-credit"
    r = client.post(url, headers=admin)
    assert (r.status_code, r.json()["detail"]) == (409, "No unapplied credit")
    r = client.post(url, headers=_headers(client, TENANT_PHONE))
    assert r.status_code == 403
    r = client.post(
        "/rto/agreements/00000000-0000-0000-0000-000000000000/apply-credit", headers=admin
    )
    assert (r.status_code, r.json()["detail"]) == (404, "Agreement not found")
    connection.execute(
        text("UPDATE rto_agreements SET is_active = false WHERE id = :a"), {"a": created["id"]}
    )
    r = client.post(url, headers=admin)
    assert (r.status_code, r.json()["detail"]) == (409, "Agreement is not active")


def test_payment_events_expose_split_entry_no(
    client: TestClient, db: Session, admin, tenant, landlord
) -> None:
    _create(client, admin)
    number = issue_number(db, tenant)
    r = simulate(client, number, 500_000, "MM-1")
    events = client.get("/payments/events", headers=admin).json()["items"]
    assert events[0]["split_entry_no"] == r["split_entry_no"] is not None
    mine = client.get("/payments/receipts/me", headers=_headers(client, TENANT_PHONE)).json()
    assert mine["items"][0]["split_entry_no"] == r["split_entry_no"]


# ---- privacy (SC-006) ----------------------------------------------------------------------


def test_no_phone_numbers_in_rto_audit_logs_or_landlord_view(
    client: TestClient, db: Session, admin, tenant, landlord, caplog
) -> None:
    caplog.set_level(logging.DEBUG)
    make_user(db, ["tenant"], TENANT2_PHONE, "Neema Said")
    number = issue_number(db, tenant)
    simulate(client, number, 300_000, "MM-0")  # unapplied before the agreement
    created = _create(client, admin, purchase_price=1_000_000, monthly_rent=100_000).json()
    client.post(f"/rto/agreements/{created['id']}/apply-credit", headers=admin)
    simulate(client, number, 900_000, "MM-1")  # fills escrow
    simulate(client, number, 10_000, "MM-2")  # skipped
    signed_webhook(client, mock_payload(transaction_id="MM-3", reference="x", amount=5_000))
    _create(client, admin, tenant_phone=TENANT2_PHONE, property_label="Kibaha unit 3")
    landlord_view = client.get("/rto/landlord/agreements", headers=_headers(client, LANDLORD_PHONE))

    rto_audit = [a for a in db.scalars(select(AuditLog)) if a.action.startswith("rto.")]
    assert {a.action for a in rto_audit} >= {
        "rto.agreement_created",
        "rto.split_posted",
        "rto.split_skipped",
        "rto.credit_applied",
    }
    audit_text = " ".join(str(a.details) for a in rto_audit)
    descriptions = " ".join(
        e.description
        for e in db.scalars(select(JournalEntry).where(JournalEntry.source_type == "rto_split"))
    )
    for needle in PHONE_DIGITS:
        assert needle not in audit_text
        assert needle not in descriptions
        assert needle not in landlord_view.text
        assert needle not in caplog.text
