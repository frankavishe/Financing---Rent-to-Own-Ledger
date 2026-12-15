import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import AuditLog, JournalEntry
from tests.conftest import admin_headers, create_account, user_headers

TENANT_PHONE = "0712345678"


@pytest.fixture
def admin(client: TestClient, db: Session) -> dict[str, str]:
    return admin_headers(client, db)


@pytest.fixture
def tenant(client: TestClient, db: Session):
    """(user, headers) for a plain tenant."""
    return user_headers(client, db, ["tenant"], TENANT_PHONE)


@pytest.fixture
def accounts(client: TestClient, admin: dict[str, str], tenant) -> dict[str, dict]:
    tenant_user, _ = tenant
    return {
        "cash": create_account(client, admin, "T-1100", "asset"),
        "escrow": create_account(client, admin, "T-2100", "liability", owner=tenant_user.id),
        "income": create_account(client, admin, "T-4000", "income"),
    }


def entry_body(debit: dict, credit: dict, amount=150_000, ref="ADJ-0001", credit_amount=None):
    return {
        "description": "Opening deposit",
        "reference": ref,
        "lines": [
            {"account_id": debit["id"], "side": "D", "amount": amount},
            {
                "account_id": credit["id"],
                "side": "C",
                "amount": amount if credit_amount is None else credit_amount,
            },
        ],
    }


def balance(client: TestClient, headers, account: dict) -> dict:
    r = client.get(f"/ledger/accounts/{account['id']}", headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["account"]["balance"]


def post(client: TestClient, headers, body: dict):
    return client.post("/ledger/entries", json=body, headers=headers)


def money_fields_have_currency(obj) -> None:
    """Every money object ({'amount': <int>, ...}) in the payload must carry currency TZS."""
    if isinstance(obj, dict):
        if isinstance(obj.get("amount"), int):
            assert obj.get("currency") == "TZS", obj
            assert set(obj) == {"amount", "currency"}, obj
        for value in obj.values():
            money_fields_have_currency(value)
    elif isinstance(obj, list):
        for value in obj:
            money_fields_have_currency(value)


# ---- access control ------------------------------------------------------------------------


def test_requires_authentication(client: TestClient) -> None:
    assert client.get("/ledger/accounts").status_code == 401
    assert client.post("/ledger/entries", json={}).status_code == 401


def test_tenant_cannot_write_or_see_admin_views(client: TestClient, tenant, accounts) -> None:
    _, headers = tenant
    body = {"code": "X1", "name": "Nope", "type": "asset"}
    assert client.post("/ledger/accounts", json=body, headers=headers).status_code == 403
    assert (
        post(client, headers, entry_body(accounts["cash"], accounts["escrow"])).status_code == 403
    )
    assert client.get("/ledger/entries", headers=headers).status_code == 403
    assert client.get("/ledger/trial-balance", headers=headers).status_code == 403


# ---- accounts ------------------------------------------------------------------------------


def test_create_account(client: TestClient, admin, tenant) -> None:
    tenant_user, _ = tenant
    acct = create_account(client, admin, "2100-T1", "liability", owner=tenant_user.id)
    assert acct["balance"] == {"amount": 0, "currency": "TZS"}
    assert acct["currency"] == "TZS"
    assert acct["owner_user_id"] == str(tenant_user.id)
    assert acct["is_active"] is True


def test_duplicate_code_conflicts(client: TestClient, admin) -> None:
    create_account(client, admin, "DUP-1")
    r = client.post(
        "/ledger/accounts", json={"code": "DUP-1", "name": "Again", "type": "asset"}, headers=admin
    )
    assert r.status_code == 409
    assert r.json()["detail"] == "Account code already exists"


def test_invalid_account_input(client: TestClient, admin) -> None:
    bad = [
        {"code": "X2", "name": "Bad type", "type": "cash"},
        {"code": "has space", "name": "Bad code", "type": "asset"},
        {
            "code": "X3",
            "name": "Unknown owner",
            "type": "asset",
            "owner_user_id": str(uuid.uuid4()),
        },
    ]
    for body in bad:
        assert client.post("/ledger/accounts", json=body, headers=admin).status_code == 422, body


def test_seeded_chart_is_visible_to_admin(client: TestClient, admin) -> None:
    codes = [a["code"] for a in client.get("/ledger/accounts", headers=admin).json()]
    assert {"1100", "3000"} <= set(codes)


# ---- posting -------------------------------------------------------------------------------


def test_post_balanced_entry_updates_balances(client: TestClient, admin, accounts) -> None:
    r = post(client, admin, entry_body(accounts["cash"], accounts["escrow"]))
    assert r.status_code == 201, r.text
    entry = r.json()
    assert entry["entry_no"] > 0
    assert entry["source_type"] == "manual_adjustment"
    assert entry["source_ref"] == "ADJ-0001"
    assert entry["total"] == {"amount": 150_000, "currency": "TZS"}
    assert entry["reverses_entry_id"] is None and entry["reversed_by_entry_id"] is None
    assert [(p["account_code"], p["side"]) for p in entry["postings"]] == [
        ("T-1100", "D"),
        ("T-2100", "C"),
    ]
    money_fields_have_currency(entry)

    # Asset is debit-normal, liability credit-normal: both show +150,000.
    assert balance(client, admin, accounts["cash"]) == {"amount": 150_000, "currency": "TZS"}
    assert balance(client, admin, accounts["escrow"]) == {"amount": 150_000, "currency": "TZS"}


def test_unbalanced_entry_rejected_and_nothing_persists(
    client: TestClient, db: Session, admin, accounts
) -> None:
    body = entry_body(accounts["cash"], accounts["escrow"], credit_amount=140_000)
    r = post(client, admin, body)
    assert r.status_code == 422
    assert r.json()["detail"] == "Debits (150000) must equal credits (140000)"
    assert db.scalar(select(JournalEntry).where(JournalEntry.source_ref == "ADJ-0001")) is None
    assert balance(client, admin, accounts["cash"])["amount"] == 0


@pytest.mark.parametrize("amount", [1500.5, 1500.0, "1500", 0, -10])
def test_non_integer_or_non_positive_amounts_rejected(
    client: TestClient, admin, accounts, amount
) -> None:
    r = post(client, admin, entry_body(accounts["cash"], accounts["escrow"], amount=amount))
    assert r.status_code == 422


def test_single_line_rejected(client: TestClient, admin, accounts) -> None:
    body = entry_body(accounts["cash"], accounts["escrow"])
    body["lines"] = body["lines"][:1]
    assert post(client, admin, body).status_code == 422


def test_unknown_or_inactive_account_rejected(
    client: TestClient, db: Session, admin, accounts
) -> None:
    ghost = {"id": str(uuid.uuid4())}
    r = post(client, admin, entry_body(accounts["cash"], ghost))
    assert r.status_code == 422
    assert r.json()["detail"].startswith("Account not found or inactive")

    db.execute(
        text("UPDATE ledger_accounts SET is_active = false WHERE id = :id"),
        {"id": accounts["income"]["id"]},
    )
    r = post(client, admin, entry_body(accounts["cash"], accounts["income"], ref="ADJ-INACTIVE"))
    assert r.status_code == 422


def test_idempotent_replay_and_conflict(client: TestClient, db: Session, admin, accounts) -> None:
    body = entry_body(accounts["cash"], accounts["escrow"])
    first = post(client, admin, body)
    assert first.status_code == 201
    for _ in range(10):
        replay = post(client, admin, body)
        assert replay.status_code == 200
        assert replay.json()["id"] == first.json()["id"]
    count = db.scalar(text("SELECT count(*) FROM journal_entries WHERE source_ref = 'ADJ-0001'"))
    assert count == 1
    assert balance(client, admin, accounts["cash"])["amount"] == 150_000

    conflict = post(client, admin, entry_body(accounts["cash"], accounts["escrow"], amount=1))
    assert conflict.status_code == 409
    assert conflict.json()["detail"] == "Reference already used for a different entry"


def test_trial_balance_balances(client: TestClient, admin, accounts) -> None:
    post(client, admin, entry_body(accounts["cash"], accounts["escrow"]))
    post(client, admin, entry_body(accounts["cash"], accounts["income"], amount=40_000, ref="R2"))
    r = client.get("/ledger/trial-balance", headers=admin)
    assert r.status_code == 200
    tb = r.json()
    assert tb["balanced"] is True
    assert tb["total_debits"] == tb["total_credits"]
    assert tb["total_debits"]["amount"] >= 190_000
    rows = {row["code"]: row for row in tb["rows"]}
    assert rows["T-1100"]["debits"]["amount"] == 190_000
    assert rows["T-1100"]["balance"]["amount"] == 190_000
    assert rows["T-4000"]["balance"]["amount"] == 40_000
    money_fields_have_currency(tb)


def test_entries_list_and_detail(client: TestClient, admin, accounts) -> None:
    created = post(client, admin, entry_body(accounts["cash"], accounts["escrow"])).json()
    page = client.get("/ledger/entries?limit=5", headers=admin).json()
    assert page["items"][0]["id"] == created["id"]
    assert page["limit"] == 5 and page["total"] >= 1
    detail = client.get(f"/ledger/entries/{created['id']}", headers=admin)
    assert detail.status_code == 200
    assert detail.json()["entry_no"] == created["entry_no"]
    assert client.get(f"/ledger/entries/{uuid.uuid4()}", headers=admin).status_code == 404


def test_ledger_actions_are_audited_without_phone(
    client: TestClient, db: Session, admin, accounts
) -> None:
    entry = post(client, admin, entry_body(accounts["cash"], accounts["escrow"])).json()
    created = list(db.scalars(select(AuditLog).where(AuditLog.action == "ledger.account_created")))
    assert len(created) == 3
    assert created[0].actor_type == "user" and created[0].actor_id is not None
    [posted] = db.scalars(select(AuditLog).where(AuditLog.action == "ledger.entry_posted"))
    assert posted.entity_id == entry["id"]
    assert posted.details["entry_no"] == entry["entry_no"]
    assert posted.details["total"] == 150_000
    for row in [*created, posted]:
        dumped = str(row.details)
        assert "712345678" not in dumped and "754000111" not in dumped


# ---- reversal (US2) ------------------------------------------------------------------------


def reverse(client: TestClient, headers, entry_id: str, reason="Posted to wrong tenant"):
    return client.post(
        f"/ledger/entries/{entry_id}/reverse", json={"reason": reason}, headers=headers
    )


def test_reverse_mirrors_and_restores_balances(
    client: TestClient, db: Session, admin, accounts
) -> None:
    original = post(client, admin, entry_body(accounts["cash"], accounts["escrow"])).json()
    r = reverse(client, admin, original["id"])
    assert r.status_code == 201, r.text
    rev = r.json()
    assert rev["source_type"] == "reversal"
    assert rev["reverses_entry_id"] == original["id"]
    assert rev["description"] == "Posted to wrong tenant"
    assert [(p["account_code"], p["side"], p["amount"]["amount"]) for p in rev["postings"]] == [
        ("T-1100", "C", 150_000),
        ("T-2100", "D", 150_000),
    ]
    assert balance(client, admin, accounts["cash"])["amount"] == 0
    assert balance(client, admin, accounts["escrow"])["amount"] == 0

    again = client.get(f"/ledger/entries/{original['id']}", headers=admin).json()
    assert again["reversed_by_entry_id"] == rev["id"]

    [audit] = db.scalars(select(AuditLog).where(AuditLog.action == "ledger.entry_reversed"))
    assert audit.entity_id == original["id"]
    assert audit.details["reversal_entry_no"] == rev["entry_no"]


def test_reverse_twice_or_reverse_a_reversal_conflicts(client: TestClient, admin, accounts) -> None:
    original = post(client, admin, entry_body(accounts["cash"], accounts["escrow"])).json()
    rev = reverse(client, admin, original["id"]).json()

    twice = reverse(client, admin, original["id"])
    assert twice.status_code == 409
    assert twice.json()["detail"] == "Entry already reversed"

    of_reversal = reverse(client, admin, rev["id"])
    assert of_reversal.status_code == 409
    assert of_reversal.json()["detail"] == "A reversal cannot be reversed"


def test_reverse_unknown_forbidden_and_invalid(client: TestClient, admin, tenant, accounts) -> None:
    assert reverse(client, admin, str(uuid.uuid4())).status_code == 404
    original = post(client, admin, entry_body(accounts["cash"], accounts["escrow"])).json()
    _, tenant_headers = tenant
    assert reverse(client, tenant_headers, original["id"]).status_code == 403
    assert reverse(client, admin, original["id"], reason="x").status_code == 422


# ---- owner views (US3) ---------------------------------------------------------------------


def test_tenant_sees_only_own_accounts(client: TestClient, admin, tenant, accounts) -> None:
    _, headers = tenant
    listed = client.get("/ledger/accounts", headers=headers).json()
    assert [a["code"] for a in listed] == ["T-2100"]
    assert (
        client.get(f"/ledger/accounts/{accounts['escrow']['id']}", headers=headers).status_code
        == 200
    )
    assert (
        client.get(f"/ledger/accounts/{accounts['cash']['id']}", headers=headers).status_code == 404
    )


def test_other_tenant_gets_not_found(client: TestClient, db: Session, accounts) -> None:
    _, other = user_headers(client, db, ["tenant"], "0687000222")
    r = client.get(f"/ledger/accounts/{accounts['escrow']['id']}", headers=other)
    assert r.status_code == 404
    assert r.json()["detail"] == "Account not found"
    assert client.get("/ledger/accounts", headers=other).json() == []
    assert client.get(f"/ledger/accounts/{uuid.uuid4()}", headers=other).status_code == 404


def test_statement_running_balance_and_pagination(
    client: TestClient, admin, tenant, accounts
) -> None:
    cash, escrow = accounts["cash"], accounts["escrow"]
    first = post(client, admin, entry_body(cash, escrow, amount=100_000, ref="S1")).json()
    post(client, admin, entry_body(cash, escrow, amount=50_000, ref="S2"))
    reverse(client, admin, first["id"], reason="Wrong amount")

    _, headers = tenant
    r = client.get(f"/ledger/accounts/{escrow['id']}", headers=headers)
    assert r.status_code == 200
    stmt = r.json()
    assert stmt["total_lines"] == 3
    assert stmt["account"]["balance"]["amount"] == 50_000
    # Newest first; running balance is the balance right after that line.
    got = [
        (ln["side"], ln["amount"]["amount"], ln["running_balance"]["amount"])
        for ln in stmt["lines"]
    ]
    assert got == [("D", 100_000, 50_000), ("C", 50_000, 150_000), ("C", 100_000, 100_000)]
    money_fields_have_currency(stmt)

    page2 = client.get(f"/ledger/accounts/{escrow['id']}?limit=2&offset=2", headers=headers).json()
    assert [ln["running_balance"]["amount"] for ln in page2["lines"]] == [100_000]
    assert page2["limit"] == 2 and page2["offset"] == 2
    assert (
        client.get(f"/ledger/accounts/{escrow['id']}?limit=0", headers=headers).status_code == 422
    )
