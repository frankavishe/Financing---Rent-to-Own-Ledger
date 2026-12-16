"""Payments intake API (Phase 003) against real PostgreSQL."""

import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import AuditLog, JournalEntry, PaymentEvent, SuspenseAllocation
from app.services import payments as payments_service
from tests.conftest import (
    admin_headers,
    bearer,
    login_token,
    make_tenant,
    make_user,
    mock_payload,
    signed_webhook,
)

TENANT_PHONE = "0712345123"
OTHER_PHONE = "0713999888"
UNISSUED_VALID = "900000000001"  # valid Luhn, never issued
LUHN_INVALID = "900000000000"


@pytest.fixture
def admin(client: TestClient, db: Session) -> dict[str, str]:
    return admin_headers(client, db)


@pytest.fixture
def tenant(db: Session):
    return make_tenant(db, TENANT_PHONE)


@pytest.fixture
def control(client: TestClient, admin, tenant) -> dict:
    r = client.post("/payments/control-numbers", json={"phone": TENANT_PHONE}, headers=admin)
    assert r.status_code == 201, r.text
    return r.json()


def _tenant_headers(client: TestClient, phone: str = TENANT_PHONE) -> dict[str, str]:
    return bearer(login_token(client, phone))


def _balance(client: TestClient, admin, code: str) -> int:
    rows = client.get("/ledger/trial-balance", headers=admin).json()["rows"]
    return next((r["balance"]["amount"] for r in rows if r["code"] == code), 0)


def _entry_lines(db: Session, entry_no: int) -> set[tuple[str, str, int]]:
    entry = db.scalars(select(JournalEntry).where(JournalEntry.entry_no == entry_no)).one()
    return {(p.account.code, p.side, p.amount) for p in entry.postings}


def _audit(db: Session, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def _count(db: Session, model) -> int:
    return db.scalar(select(func.count()).select_from(model)) or 0


# ---- US1: control numbers ------------------------------------------------------------------


def test_issue_control_number(client: TestClient, db: Session, admin, tenant, control) -> None:
    assert len(control["number"]) == 12 and control["number"].startswith("9")
    assert control["tenant_user_id"] == str(tenant.id)
    assert control["tenant_name"] == "Amina Juma"
    assert control["receipts_account_code"] == f"2100-{tenant.id.hex[:12]}"
    assert _balance(client, admin, control["receipts_account_code"]) == 0

    again = client.post("/payments/control-numbers", json={"phone": TENANT_PHONE}, headers=admin)
    assert again.status_code == 200
    assert again.json()["number"] == control["number"]

    [issued] = _audit(db, "payments.control_number_issued")
    assert issued.details["number"] == control["number"]


def test_issue_errors(client: TestClient, db: Session, admin) -> None:
    r = client.post("/payments/control-numbers", json={"phone": "0719000000"}, headers=admin)
    assert r.status_code == 404
    make_user(db, ["landlord"], "0718000000")
    r = client.post("/payments/control-numbers", json={"phone": "0718000000"}, headers=admin)
    assert (r.status_code, r.json()["detail"]) == (422, "User is not a tenant")
    r = client.post("/payments/control-numbers", json={"phone": "12"}, headers=admin)
    assert r.status_code == 422


def test_tenant_cannot_issue(client: TestClient, tenant) -> None:
    r = client.post(
        "/payments/control-numbers", json={"phone": TENANT_PHONE}, headers=_tenant_headers(client)
    )
    assert r.status_code == 403
    assert client.post("/payments/control-numbers", json={"phone": TENANT_PHONE}).status_code == 401


# ---- US1: ingest ---------------------------------------------------------------------------


def test_matched_payment_posts_to_tenant(client: TestClient, db: Session, admin, control) -> None:
    r = signed_webhook(client, mock_payload(reference=control["number"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["outcome"], body["duplicate"], body["mismatch"]) == ("matched", False, False)

    receipts = control["receipts_account_code"]
    assert _entry_lines(db, body["entry_no"]) == {("1100", "D", 250000), (receipts, "C", 250000)}
    entry = db.scalars(select(JournalEntry).where(JournalEntry.entry_no == body["entry_no"])).one()
    assert (entry.source_type, entry.source_ref) == ("mobile_money_receipt", "mock:MM-0001")
    assert (entry.actor_type, entry.actor_id) == ("system", None)

    event = db.get(PaymentEvent, body["event_id"])
    assert event.payer_masked == "+255 7•• ••• 123"
    assert event.provider_paid_at is not None
    assert len(event.payload_sha256) == 64
    [received] = _audit(db, "payments.received")
    assert received.details["outcome"] == "matched"


def test_formatted_reference_still_matches(client: TestClient, control) -> None:
    n = control["number"]
    spaced = f" {n[:4]} {n[4:8]}-{n[8:]} "
    assert signed_webhook(client, mock_payload(reference=spaced)).json()["outcome"] == "matched"


def test_bad_signature_posts_nothing(client: TestClient, db: Session, control) -> None:
    entries = _count(db, JournalEntry)
    for sig in ("00", ""):
        r = signed_webhook(client, mock_payload(reference=control["number"]), signature=sig)
        assert (r.status_code, r.json()["detail"]) == (401, "Invalid signature")
    assert _count(db, PaymentEvent) == 0
    assert _count(db, JournalEntry) == entries
    assert len(_audit(db, "payments.signature_rejected")) == 2


def test_malformed_notification(client: TestClient, db: Session) -> None:
    from app.adapters.payments import get_mock_provider

    raw = b"not json"
    sig = get_mock_provider().sign(raw)
    r = client.post("/payments/webhooks/mock", content=raw, headers={"X-Mock-Signature": sig})
    assert r.status_code == 400
    r = signed_webhook(client, mock_payload(transaction_id=...))
    assert r.status_code == 400
    assert _count(db, PaymentEvent) == 0


def test_replay_ten_times_posts_once(client: TestClient, db: Session, control) -> None:
    """SC-001."""
    payload = mock_payload(reference=control["number"])
    results = [signed_webhook(client, payload).json() for _ in range(10)]
    assert [r["duplicate"] for r in results] == [False] + [True] * 9
    assert len({r["entry_no"] for r in results}) == 1
    assert _count(db, PaymentEvent) == 1
    assert (
        db.scalar(select(func.count()).where(JournalEntry.source_type == "mobile_money_receipt"))
        == 1
    )


def test_replay_with_different_content_is_flagged(
    client: TestClient, db: Session, admin, control
) -> None:
    signed_webhook(client, mock_payload(reference=control["number"]))
    r = signed_webhook(client, mock_payload(reference=control["number"], amount=999)).json()
    assert (r["duplicate"], r["mismatch"], r["outcome"]) == (True, True, "matched")
    assert _balance(client, admin, control["receipts_account_code"]) == 250000
    [flag] = _audit(db, "payments.duplicate_mismatch")
    assert flag.details["fields"] == ["amount"]


def test_invalid_content_is_recorded_as_rejected(client: TestClient, db: Session, control) -> None:
    entries = _count(db, JournalEntry)
    r = signed_webhook(client, mock_payload(reference=control["number"], amount=10.5))
    assert r.status_code == 200
    assert (r.json()["outcome"], r.json()["entry_no"]) == ("rejected", None)
    event = db.get(PaymentEvent, r.json()["event_id"])
    assert "whole number" in event.reject_reason
    assert _count(db, JournalEntry) == entries

    again = signed_webhook(client, mock_payload(reference=control["number"], amount=10.5)).json()
    assert (again["duplicate"], again["outcome"]) == (True, "rejected")
    assert _count(db, PaymentEvent) == 1


def test_non_tzs_is_rejected(client: TestClient, control) -> None:
    r = signed_webhook(client, mock_payload(reference=control["number"], currency="USD")).json()
    assert r["outcome"] == "rejected"


def test_lost_ingest_race_is_a_duplicate(
    client: TestClient, db: Session, control, monkeypatch
) -> None:
    """A concurrent twin that slipped past the pre-check still posts nothing new."""
    payload = mock_payload(reference=control["number"])
    first = signed_webhook(client, payload).json()
    monkeypatch.setattr(payments_service, "_event_by_txn", _first_call_misses())
    second = signed_webhook(client, payload).json()
    assert second["duplicate"] is True
    assert second["entry_no"] == first["entry_no"]
    assert _count(db, PaymentEvent) == 1


def _first_call_misses():
    original = payments_service._event_by_txn
    calls = {"n": 0}

    def patched(db, provider, txn_id):
        calls["n"] += 1
        return None if calls["n"] == 1 else original(db, provider, txn_id)

    return patched


# ---- US2: suspense and allocation ----------------------------------------------------------


@pytest.mark.parametrize("reference", [UNISSUED_VALID, LUHN_INVALID, "garbage"])
def test_unmatched_goes_to_suspense(client: TestClient, db: Session, admin, reference: str) -> None:
    r = signed_webhook(client, mock_payload(reference=reference, amount=80000)).json()
    assert r["outcome"] == "suspense"
    assert _entry_lines(db, r["entry_no"]) == {("1100", "D", 80000), ("2900", "C", 80000)}


def test_deactivated_number_goes_to_suspense(
    client: TestClient, db: Session, connection, control
) -> None:
    connection.execute(
        text("UPDATE control_numbers SET is_active = false WHERE number = :n"),
        {"n": control["number"]},
    )
    r = signed_webhook(client, mock_payload(reference=control["number"])).json()
    assert r["outcome"] == "suspense"


@pytest.fixture
def suspense_event(client: TestClient) -> dict:
    r = signed_webhook(client, mock_payload(transaction_id="MM-S1", reference="x", amount=80000))
    assert r.json()["outcome"] == "suspense"
    return r.json()


def _allocate(
    client: TestClient, admin, event_id: str, phone: str = TENANT_PHONE, note="Payer called; typo"
):
    return client.post(
        f"/payments/events/{event_id}/allocate",
        json={"tenant_phone": phone, "note": note},
        headers=admin,
    )


def test_allocate_suspense(client: TestClient, db: Session, admin, control, suspense_event) -> None:
    r = _allocate(client, admin, suspense_event["event_id"])
    assert r.status_code == 201, r.text
    out = r.json()
    assert out["status"] == "allocated"
    assert out["tenant_user_id"] == control["tenant_user_id"]
    receipts = control["receipts_account_code"]
    assert _entry_lines(db, out["allocation_entry_no"]) == {
        ("2900", "D", 80000),
        (receipts, "C", 80000),
    }
    entry = db.scalars(
        select(JournalEntry).where(JournalEntry.entry_no == out["allocation_entry_no"])
    ).one()
    assert entry.source_type == "suspense_allocation"
    assert entry.source_ref == f"alloc:{suspense_event['event_id']}"
    assert entry.actor_type == "user" and entry.actor_id is not None
    assert "Payer called; typo" in entry.description
    assert _balance(client, admin, "2900") == 0
    assert _balance(client, admin, receipts) == 80000
    [audit] = _audit(db, "payments.suspense_allocated")
    assert audit.details["amount"] == 80000

    again = _allocate(client, admin, suspense_event["event_id"])
    assert (again.status_code, again.json()["detail"]) == (409, "Payment already allocated")


def test_allocate_errors(client: TestClient, db: Session, admin, control, suspense_event) -> None:
    matched = signed_webhook(client, mock_payload(reference=control["number"])).json()
    r = _allocate(client, admin, matched["event_id"])
    assert (r.status_code, r.json()["detail"]) == (409, "Only suspense payments can be allocated")
    r = _allocate(client, admin, "00000000-0000-0000-0000-000000000000")
    assert r.status_code == 404
    make_user(db, ["landlord"], "0718000000")
    r = _allocate(client, admin, suspense_event["event_id"], phone="0718000000")
    assert r.status_code == 422
    r = _allocate(client, admin, suspense_event["event_id"], phone="0719000000")
    assert r.status_code == 404
    r = _allocate(client, admin, suspense_event["event_id"], note="x")
    assert r.status_code == 422


def test_allocate_creates_missing_receipts_account(
    client: TestClient, db: Session, admin, suspense_event
) -> None:
    other = make_tenant(db, OTHER_PHONE, "Baraka Mushi")
    r = _allocate(client, admin, suspense_event["event_id"], phone=OTHER_PHONE)
    assert r.status_code == 201
    assert _balance(client, admin, f"2100-{other.id.hex[:12]}") == 80000
    assert payments_service.active_control_number(db, other.id) is None  # no number issued


def test_lost_allocation_race_allocates_once(
    client: TestClient, db: Session, admin, tenant, suspense_event, monkeypatch
) -> None:
    """SC-006: a second allocation that slips past the pre-check is stopped by the DB."""
    assert _allocate(client, admin, suspense_event["event_id"]).status_code == 201
    monkeypatch.setattr(payments_service, "_allocation_for", lambda db, event_id: None)
    same = _allocate(client, admin, suspense_event["event_id"])  # identical replay
    assert same.status_code == 409
    other = make_tenant(db, OTHER_PHONE)
    different = _allocate(client, admin, suspense_event["event_id"], phone=OTHER_PHONE)
    assert different.status_code == 409
    assert _count(db, SuspenseAllocation) == 1
    assert _balance(client, admin, f"2100-{other.id.hex[:12]}") == 0


def test_ledger_reconciles(client: TestClient, admin, control) -> None:
    """SC-004: clearing equals all valid receipts; the trial balance balances."""
    signed_webhook(
        client, mock_payload(transaction_id="A", reference=control["number"], amount=100)
    )
    s = signed_webhook(client, mock_payload(transaction_id="B", reference="nope", amount=40)).json()
    signed_webhook(client, mock_payload(transaction_id="C", reference=control["number"], amount=0))
    signed_webhook(
        client, mock_payload(transaction_id="A", reference=control["number"], amount=100)
    )
    _allocate(client, admin, s["event_id"])
    tb = client.get("/ledger/trial-balance", headers=admin).json()
    assert tb["balanced"] is True
    assert _balance(client, admin, "1100") == 140
    assert _balance(client, admin, control["receipts_account_code"]) == 140


def test_list_events_filters(client: TestClient, admin, control) -> None:
    signed_webhook(client, mock_payload(transaction_id="M1", reference=control["number"]))
    s1 = signed_webhook(client, mock_payload(transaction_id="S1", reference="x")).json()
    signed_webhook(client, mock_payload(transaction_id="S2", reference="y"))
    signed_webhook(client, mock_payload(transaction_id="R1", amount=-1))
    _allocate(client, admin, s1["event_id"])

    def ids(status: str | None = None) -> list[str]:
        q = f"?status={status}" if status else ""
        page = client.get(f"/payments/events{q}", headers=admin).json()
        assert page["simulator_enabled"] is True
        return [e["provider_txn_id"] for e in page["items"]]

    assert ids() == ["R1", "S2", "S1", "M1"]
    assert ids("matched") == ["M1"]
    assert ids("suspense") == ["S2"]
    assert ids("allocated") == ["S1"]
    assert ids("rejected") == ["R1"]
    assert client.get("/payments/events?status=bogus", headers=admin).status_code == 422
    page = client.get("/payments/events?limit=2&offset=1", headers=admin).json()
    assert (page["total"], [e["provider_txn_id"] for e in page["items"]]) == (4, ["S2", "S1"])
    first = client.get("/payments/events?status=matched", headers=admin).json()["items"][0]
    assert first["amount"] == {"amount": 250000, "currency": "TZS"}


# ---- US3: tenant views ---------------------------------------------------------------------


def test_tenant_sees_own_number_and_receipts(
    client: TestClient, db: Session, admin, control
) -> None:
    signed_webhook(client, mock_payload(transaction_id="M1", reference=control["number"]))
    s = signed_webhook(client, mock_payload(transaction_id="S1", reference="x", amount=5)).json()
    headers = _tenant_headers(client)

    me = client.get("/payments/control-numbers/me", headers=headers)
    assert me.status_code == 200 and me.json()["number"] == control["number"]
    receipts = client.get("/payments/receipts/me", headers=headers).json()
    assert [e["provider_txn_id"] for e in receipts["items"]] == ["M1"]  # suspense is hidden

    make_tenant(db, OTHER_PHONE)
    other = _tenant_headers(client, OTHER_PHONE)
    r = client.get("/payments/control-numbers/me", headers=other)
    assert (r.status_code, r.json()["detail"]) == (404, "No control number issued")
    assert client.get("/payments/receipts/me", headers=other).json()["items"] == []

    _allocate(client, admin, s["event_id"], phone=OTHER_PHONE)
    assert [
        e["provider_txn_id"]
        for e in client.get("/payments/receipts/me", headers=other).json()["items"]
    ] == ["S1"]
    assert [
        e["provider_txn_id"]
        for e in client.get("/payments/receipts/me", headers=headers).json()["items"]
    ] == ["M1"]


def test_tenant_forbidden_on_desk(client: TestClient, tenant) -> None:
    h = _tenant_headers(client)
    assert client.get("/payments/events", headers=h).status_code == 403
    assert (
        client.post(
            "/payments/simulate", json={"control_number": "1", "amount": 1}, headers=h
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/payments/events/00000000-0000-0000-0000-000000000000/allocate",
            json={"tenant_phone": TENANT_PHONE, "note": "abc"},
            headers=h,
        ).status_code
        == 403
    )


# ---- US4: simulator ------------------------------------------------------------------------


def test_simulate(client: TestClient, db: Session, admin, control) -> None:
    r = client.post(
        "/payments/simulate",
        json={"control_number": control["number"], "amount": 250000},
        headers=admin,
    )
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "matched"
    event = db.get(PaymentEvent, r.json()["event_id"])
    assert event.provider_txn_id.startswith("SIM-") and event.payer_masked == "unknown"

    body = {"control_number": UNISSUED_VALID, "amount": 10, "transaction_id": "SIM-X"}
    first = client.post("/payments/simulate", json=body, headers=admin).json()
    second = client.post("/payments/simulate", json=body, headers=admin).json()
    assert (first["outcome"], first["duplicate"], second["duplicate"]) == ("suspense", False, True)

    bad = {"control_number": control["number"], "amount": 10.5}
    assert client.post("/payments/simulate", json=bad, headers=admin).status_code == 422


def test_simulator_disabled_in_production(client: TestClient, admin, monkeypatch) -> None:
    prod = get_settings().model_copy(update={"app_env": "production"})
    monkeypatch.setattr("app.api.payments.get_settings", lambda: prod)
    r = client.post(
        "/payments/simulate", json={"control_number": UNISSUED_VALID, "amount": 1}, headers=admin
    )
    assert (r.status_code, r.json()["detail"]) == (404, "Simulator disabled")
    assert client.get("/payments/events", headers=admin).json()["simulator_enabled"] is False


# ---- privacy (SC-007) ----------------------------------------------------------------------


def test_no_phone_numbers_in_audit_events_or_logs(
    client: TestClient, db: Session, admin, control, caplog
) -> None:
    caplog.set_level(logging.DEBUG)
    payer = "255744556677"
    signed_webhook(
        client, mock_payload(transaction_id="P1", reference=control["number"], msisdn=payer)
    )
    s = signed_webhook(
        client, mock_payload(transaction_id="P2", reference="x", msisdn=payer)
    ).json()
    signed_webhook(client, mock_payload(transaction_id="P1", reference="x", msisdn=payer))
    signed_webhook(client, mock_payload(transaction_id="P3"), signature="00")
    _allocate(client, admin, s["event_id"])

    needles = ["712345123", "744556677"]
    audit_text = " ".join(str(a.details) for a in db.scalars(select(AuditLog)))
    event_text = " ".join(
        f"{e.payer_masked} {e.control_number_raw}" for e in db.scalars(select(PaymentEvent))
    )
    descriptions = " ".join(e.description for e in db.scalars(select(JournalEntry)))
    for needle in needles:
        assert needle not in audit_text
        assert needle not in event_text
        assert needle not in descriptions
        assert needle not in caplog.text


# ---- phase 007: allocation to a Chama member -----------------------------------------------


def test_allocate_to_chama_member_requires_platform_admin(
    client: TestClient, db: Session, admin, suspense_event
) -> None:
    from tests.conftest import make_chama, make_chama_member

    chama, admins = make_chama(db)
    member, _ = make_chama_member(db, chama, "0713000201")
    body = {"chama_id": str(chama.id), "user_id": str(member.id), "note": "Wrong number"}
    url = f"/payments/events/{suspense_event['event_id']}/allocate-chama"
    chama_admin = bearer(login_token(client, admins[0].phone_e164))
    assert client.post(url, json=body, headers=chama_admin).status_code == 403
    r = client.post(url, json=body, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "allocated"
    assert "0713000201" not in r.text and "713000201" not in r.text
