"""Phase 005 API: late terms, status, late-check, ending, /me/last, status filter and privacy."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.rto import dar_date, late_month_indices
from app.models import AuditLog, RtoLateFee
from tests.conftest import (
    admin_headers,
    bearer,
    dar,
    issue_number,
    login_token,
    make_landlord,
    make_tenant,
    pay_at,
)

TENANT_PHONE, LANDLORD_PHONE = "0712345123", "0754222333"
PHONE_DIGITS = ("712345123", "754222333", "713000444")
OLD_START = "2026-03-05"  # long in default by now


@pytest.fixture
def admin(client: TestClient, db: Session) -> dict:
    return admin_headers(client, db)


@pytest.fixture
def tenant(db: Session):
    return make_tenant(db, TENANT_PHONE)


@pytest.fixture
def landlord(db: Session):
    return make_landlord(db, LANDLORD_PHONE)


def _create(client: TestClient, admin: dict, tenant_phone=TENANT_PHONE, **extra):
    body = {
        "tenant_phone": tenant_phone,
        "landlord_phone": LANDLORD_PHONE,
        "property_label": "Kigamboni plot 12, house B",
        "purchase_price": 20_000_000,
        "monthly_rent": 200_000,
        "start_date": extra.pop("start_date", OLD_START),
        **extra,
    }
    return client.post("/rto/agreements", json=body, headers=admin)


def _today():
    return dar_date(datetime.now(UTC))


# ---- US1: terms and status -----------------------------------------------------------------


def test_create_uses_default_late_terms(client, admin, tenant, landlord) -> None:
    r = _create(client, admin, start_date=_today().isoformat())
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["grace_days"], body["late_fee_pct"], body["default_after_months"]) == (
        7,
        "5.00",
        3,
    )
    assert body["status"] == "current" and body["late_fees"] == [] and body["ending"] is None
    assert body["next_due_date"] == _today().isoformat()


def test_create_with_explicit_terms(client, admin, tenant, landlord) -> None:
    r = _create(client, admin, grace_days=0, late_fee_pct="2.5", default_after_months=1)
    assert r.status_code == 201, r.text
    assert (r.json()["grace_days"], r.json()["late_fee_pct"]) == (0, "2.50")
    assert r.json()["default_after_months"] == 1


@pytest.mark.parametrize(
    ("extra", "detail"),
    [
        ({"grace_days": 29}, "Grace period must be between 0 and 28 days"),
        ({"late_fee_pct": "30"}, "Late fee must be between 0.00% and 25.00%"),
        ({"late_fee_pct": "5.001"}, "Late fee must be a percentage"),
        ({"default_after_months": 0}, "Default threshold must be between 1 and 12"),
    ],
)
def test_create_rejects_bad_late_terms(client, admin, tenant, landlord, extra, detail) -> None:
    r = _create(client, admin, **extra)
    assert r.status_code == 422
    assert r.json()["detail"].startswith(detail)


def test_old_unpaid_agreement_is_in_default(client, admin, tenant, landlord) -> None:
    body = _create(client, admin).json()
    late = late_month_indices(dar(2026, 3, 5).date(), 200_000, 7, 0, _today())
    assert body["status"] == "in_default"
    assert body["late_months"] == len(late) >= 3
    assert body["days_late"] > 0
    assert body["fees_owed"]["amount"] == 10_000 * len(late)  # pending, shown but not written
    # Overdue: the rent of every late month plus its fee. The next deadline is still ahead.
    assert body["overdue_amount"]["amount"] == 210_000 * len(late)
    assert body["next_grace_deadline"] >= _today().isoformat()
    assert body["next_due_date"] > OLD_START
    assert body["paid_to_landlord"]["amount"] == 0


def test_split_shows_the_back_dated_payment_date(client, admin, db: Session, tenant, landlord):
    agreement_id = _create(client, admin).json()["id"]
    when = dar(2026, 3, 1)
    pay_at(db, issue_number(db, tenant), 500_000, "MM-1", when)
    splits = client.get(f"/rto/agreements/{agreement_id}", headers=admin).json()["splits"]
    assert len(splits) == 1
    effective = datetime.fromisoformat(splits[0]["effective_at"])
    assert effective == when
    assert datetime.fromisoformat(splits[0]["created_at"]) > effective


# ---- US2: late check -----------------------------------------------------------------------


def test_late_check_charges_once(client, admin, db: Session, tenant, landlord) -> None:
    _create(client, admin)
    first = client.post("/rto/late-check", headers=admin)
    assert first.status_code == 200, first.text
    n = first.json()["fees_charged"]
    assert first.json()["agreements_checked"] == 1 and n >= 3
    assert first.json()["fee_total"] == {"amount": 10_000 * n, "currency": "TZS"}
    second = client.post("/rto/late-check", headers=admin).json()
    assert second["fees_charged"] == 0
    assert len(db.scalars(select(RtoLateFee)).all()) == n
    runs = db.scalars(select(AuditLog).where(AuditLog.action == "rto.late_check_run")).all()
    assert len(runs) == 2


def test_late_check_is_admin_only(client, db: Session, tenant) -> None:
    headers = bearer(login_token(client, TENANT_PHONE))
    assert client.post("/rto/late-check", headers=headers).status_code == 403


# ---- US4: ending ---------------------------------------------------------------------------


def test_end_agreement(client, admin, db: Session, tenant, landlord) -> None:
    agreement_id = _create(client, admin).json()["id"]
    pay_at(db, issue_number(db, tenant), 2_000_000, "MM-1", dar(2026, 3, 1))
    r = client.post(
        f"/rto/agreements/{agreement_id}/end",
        json={"outcome": "forfeited", "reason": "Tenant moved out"},
        headers=admin,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "forfeited" and body["is_active"] is False
    ending = body["ending"]
    assert ending["reason"] == "Tenant moved out" and ending["entry_no"] is not None
    owed = ending["rent_owed"]["amount"] + ending["fees_owed"]["amount"]
    assert ending["to_landlord"]["amount"] == min(2_000_000, owed)
    assert ending["to_tenant"]["amount"] + ending["to_landlord"]["amount"] == 2_000_000
    assert body["late_fees"] and {f["trigger"] for f in body["late_fees"]} == {"ending"}

    again = client.post(
        f"/rto/agreements/{agreement_id}/end",
        json={"outcome": "converted", "reason": "Second try"},
        headers=admin,
    )
    assert again.status_code == 409 and again.json()["detail"] == "Agreement has already ended"

    # Tenant: /me is gone, /me/last shows the outcome. Landlord: no reason.
    tenant_headers = bearer(login_token(client, TENANT_PHONE))
    assert client.get("/rto/agreements/me", headers=tenant_headers).status_code == 404
    last = client.get("/rto/agreements/me/last", headers=tenant_headers)
    assert last.status_code == 200 and last.json()["ending"]["outcome"] == "forfeited"
    landlord_headers = bearer(login_token(client, LANDLORD_PHONE))
    items = client.get("/rto/landlord/agreements", headers=landlord_headers).json()["items"]
    assert items[0]["status"] == "forfeited" and items[0]["ending"]["reason"] is None


def test_end_refusals(client, admin, db: Session, tenant, landlord) -> None:
    current = _create(client, admin, start_date=_today().isoformat()).json()["id"]
    r = client.post(
        f"/rto/agreements/{current}/end",
        json={"outcome": "forfeited", "reason": "Not paying"},
        headers=admin,
    )
    assert r.status_code == 409 and r.json()["detail"] == "Agreement is not in default"
    short = client.post(
        f"/rto/agreements/{current}/end",
        json={"outcome": "forfeited", "reason": "x"},
        headers=admin,
    )
    assert short.status_code == 422
    bad = client.post(
        f"/rto/agreements/{current}/end", json={"outcome": "paused", "reason": "xyz"}, headers=admin
    )
    assert bad.status_code == 422
    missing = client.post(
        "/rto/agreements/00000000-0000-0000-0000-000000000000/end",
        json={"outcome": "forfeited", "reason": "Not paying"},
        headers=admin,
    )
    assert missing.status_code == 404
    for phone in (TENANT_PHONE, LANDLORD_PHONE):
        r = client.post(
            f"/rto/agreements/{current}/end",
            json={"outcome": "forfeited", "reason": "Not paying"},
            headers=bearer(login_token(client, phone)),
        )
        assert r.status_code == 403


def test_me_last_without_any_agreement(client, db: Session, tenant) -> None:
    headers = bearer(login_token(client, TENANT_PHONE))
    assert client.get("/rto/agreements/me/last", headers=headers).status_code == 404


# ---- US5: status filter and landlord view --------------------------------------------------


def test_status_filter(client, admin, db: Session, tenant, landlord) -> None:
    make_tenant(db, "0713000444", "Neema")
    old = _create(client, admin).json()["id"]
    new = _create(client, admin, tenant_phone="0713000444", start_date=_today().isoformat())
    new_id = new.json()["id"]

    def ids(status: str) -> tuple[list[str], int]:
        r = client.get(f"/rto/agreements?status={status}", headers=admin)
        assert r.status_code == 200, r.text
        return [a["id"] for a in r.json()["items"]], r.json()["total"]

    assert ids("in_default") == ([old], 1)
    assert ids("current") == ([new_id], 1)
    assert ids("late") == ([], 0)
    assert client.get("/rto/agreements?status=paused", headers=admin).status_code == 422
    assert client.get("/rto/agreements", headers=admin).json()["total"] == 2


def test_landlord_sees_status_and_fees_without_phones(
    client, admin, db: Session, tenant, landlord
) -> None:
    _create(client, admin)
    client.post("/rto/late-check", headers=admin)
    r = client.get("/rto/landlord/agreements", headers=bearer(login_token(client, LANDLORD_PHONE)))
    [item] = r.json()["items"]
    assert item["status"] == "in_default"
    assert item["fees_owed"]["amount"] > 0 and item["rent_owed_now"]["amount"] > 0
    assert not any(d in r.text for d in PHONE_DIGITS)


# ---- privacy (SC-007) ----------------------------------------------------------------------


def test_no_phone_numbers_in_late_rules_audit_or_logs(
    client, admin, db: Session, tenant, landlord, caplog
) -> None:
    agreement_id = _create(client, admin).json()["id"]
    number = issue_number(db, tenant)
    pay_at(db, number, 2_500_000, "MM-1", dar(2026, 3, 1))
    pay_at(db, number, 50_000, "MM-2", dar(2026, 3, 20))
    client.post("/rto/late-check", headers=admin)
    client.post(
        f"/rto/agreements/{agreement_id}/end",
        json={"outcome": "converted", "reason": "Converted to a standard lease"},
        headers=admin,
    )
    audits = db.scalars(select(AuditLog).where(AuditLog.action.like("rto.%"))).all()
    actions = {a.action for a in audits}
    assert {"rto.late_fee_charged", "rto.late_check_run", "rto.agreement_ended"} <= actions
    text = " ".join(str(a.details) for a in audits) + caplog.text
    assert not any(d in text for d in PHONE_DIGITS)
