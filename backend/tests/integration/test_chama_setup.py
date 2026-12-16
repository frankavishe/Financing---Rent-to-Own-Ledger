"""US1: a platform admin sets up a Chama with admins and a quorum; admins manage members."""

import re

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain.chama import ChamaRuleError
from app.models.audit import AuditLog
from app.models.payments import ControlNumber
from app.services import chama as chama_service
from app.services import ledger as ledger_service
from tests.conftest import (
    admin_headers,
    headers_for,
    issue_number,
    make_chama,
    make_chama_member,
    make_tenant,
    make_user,
    user_headers,
)


def _audits(db: Session, action: str) -> list[AuditLog]:
    return list(db.scalars(select(AuditLog).where(AuditLog.action == action)))


def _numbers(db: Session, user) -> list[ControlNumber]:
    return list(
        db.scalars(
            select(ControlNumber).where(
                ControlNumber.tenant_user_id == user.id, ControlNumber.is_active.is_(True)
            )
        )
    )


# ---- service -------------------------------------------------------------------------------


def test_create_chama_with_zero_pool(db: Session) -> None:
    chama, admins = make_chama(db)
    assert chama.quorum == 2
    assert {a.user_id for a in chama.admins} == {u.id for u in admins}
    assert chama.pool_account.code == f"2500-{chama.id.hex[:12]}"
    assert chama.pool_account.type == "liability"
    assert chama.pool_account.owner_user_id is None
    assert chama_service.pool_balance(db, chama) == 0
    (audit,) = _audits(db, "chama.created")
    assert audit.details["quorum"] == 2
    assert audit.details["admin_count"] == 3


@pytest.mark.parametrize(("admins", "quorum"), [(3, 3), (3, 1), (2, 2), (4, 4)])
def test_quorum_and_admin_count_refused(db: Session, admins: int, quorum: int) -> None:
    with pytest.raises(ChamaRuleError, match="Quorum must be at least 2"):
        make_chama(db, admins=admins, quorum=quorum)


def test_admin_without_role_refused(db: Session) -> None:
    good = [make_user(db, ["chama_admin"], f"075600000{i}") for i in range(2)]
    member = make_user(db, ["chama_member"], "0713000001")
    with pytest.raises(chama_service.RoleMissing):
        chama_service.create_chama(
            db,
            name="Kibaha",
            admins=[*good, member],
            quorum=2,
            actor_type="operator",
            actor_id=None,
        )


def test_duplicate_admin_refused(db: Session) -> None:
    a = [make_user(db, ["chama_admin"], f"075600000{i}") for i in range(2)]
    with pytest.raises(chama_service.DuplicateAdmin):
        chama_service.create_chama(
            db, name="Kibaha", admins=[*a, a[0]], quorum=2, actor_type="operator", actor_id=None
        )


def test_duplicate_name_refused_case_insensitive(db: Session) -> None:
    make_chama(db, name="Kibaha Land Group")
    with pytest.raises(chama_service.DuplicateChamaName):
        make_chama(db, name="  KIBAHA land group ", seed=1)


def test_add_admin_and_removal_bounds(db: Session) -> None:
    chama, admins = make_chama(db)  # 2 of 3
    with pytest.raises(chama_service.AdminRemovalBlocked):
        chama_service.remove_admin(
            db, chama_id=chama.id, user_id=admins[0].id, actor_type="operator", actor_id=None
        )
    fourth = make_user(db, ["chama_admin"], "0756999004")
    chama = chama_service.add_admin(
        db, chama_id=chama.id, user=fourth, actor_type="operator", actor_id=None
    )
    assert len(chama.admins) == 4
    with pytest.raises(chama_service.AlreadyAdmin):
        chama_service.add_admin(
            db, chama_id=chama.id, user=fourth, actor_type="operator", actor_id=None
        )
    chama = chama_service.remove_admin(
        db, chama_id=chama.id, user_id=admins[0].id, actor_type="operator", actor_id=None
    )
    assert len(chama.admins) == 3
    assert _audits(db, "chama.admin_removed")[0].details["admin_count"] == 3
    with pytest.raises(chama_service.NotChamaAdmin):
        chama_service.remove_admin(
            db, chama_id=chama.id, user_id=admins[0].id, actor_type="operator", actor_id=None
        )


def test_set_quorum_bounds(db: Session) -> None:
    chama, _ = make_chama(db, admins=4, quorum=2)
    chama = chama_service.set_quorum(
        db, chama_id=chama.id, quorum=3, actor_type="operator", actor_id=None
    )
    assert chama.quorum == 3
    (audit,) = _audits(db, "chama.quorum_changed")
    assert audit.details["from"] == 2
    assert audit.details["to"] == 3
    for bad in (1, 4):
        with pytest.raises(ChamaRuleError):
            chama_service.set_quorum(
                db, chama_id=chama.id, quorum=bad, actor_type="operator", actor_id=None
            )


def test_add_member_issues_one_chama_number(db: Session) -> None:
    chama, _ = make_chama(db)
    tenant_number = issue_number(db, make_tenant(db, "0713000222", "Rehema Ali"))
    person = db.scalars(
        select(ControlNumber.tenant_user_id).where(ControlNumber.number == tenant_number)
    ).one()
    member = db.get(type(chama.admins[0].user), person)
    member.roles = ["tenant", "chama_member"]
    db.commit()
    _, control = chama_service.add_member(
        db, chama_id=chama.id, user=member, actor_type="operator", actor_id=None
    )
    assert control.chama_id == chama.id
    assert control.receipts_account_id == chama.pool_account_id
    numbers = _numbers(db, member)
    assert len(numbers) == 2  # the tenant number stays active
    assert {n.chama_id for n in numbers} == {None, chama.id}
    (audit,) = _audits(db, "chama.member_added")
    assert audit.details["member_count"] == 1


def test_duplicate_member_and_role_refused(db: Session) -> None:
    chama, admins = make_chama(db)
    member, _ = make_chama_member(db, chama, "0713000333")
    with pytest.raises(chama_service.AlreadyMember):
        chama_service.add_member(
            db, chama_id=chama.id, user=member, actor_type="operator", actor_id=None
        )
    tenant = make_tenant(db, "0713000444")
    with pytest.raises(chama_service.RoleMissing):
        chama_service.add_member(
            db, chama_id=chama.id, user=tenant, actor_type="operator", actor_id=None
        )
    # an admin who also contributes joins as a member too
    _, control = chama_service.add_member(
        db, chama_id=chama.id, user=admins[0], actor_type="operator", actor_id=None
    )
    assert control.chama_id == chama.id


def test_remove_member_deactivates_and_readd_issues_new_number(db: Session) -> None:
    chama, _ = make_chama(db)
    member, first = make_chama_member(db, chama, "0713000555")
    chama = chama_service.remove_member(
        db, chama_id=chama.id, user_id=member.id, actor_type="operator", actor_id=None
    )
    assert chama.members == []
    db.refresh(first)
    assert first.is_active is False
    with pytest.raises(chama_service.NotMember):
        chama_service.remove_member(
            db, chama_id=chama.id, user_id=member.id, actor_type="operator", actor_id=None
        )
    _, second = chama_service.add_member(
        db, chama_id=chama.id, user=member, actor_type="operator", actor_id=None
    )
    assert second.number != first.number
    assert second.is_active


def test_member_of_two_chamas_has_two_numbers(db: Session) -> None:
    a, _ = make_chama(db, name="Kibaha Land Group")
    b, _ = make_chama(db, name="Bagamoyo Plots", seed=1)
    member, _ = make_chama_member(db, a, "0713000666")
    chama_service.add_member(db, chama_id=b.id, user=member, actor_type="operator", actor_id=None)
    assert {n.chama_id for n in _numbers(db, member)} == {a.id, b.id}


# ---- API -----------------------------------------------------------------------------------


def _create(client, headers, **over):
    body = {
        "name": "Kibaha Land Group",
        "admin_phones": ["0756100001", "0756100002", "0756100003"],
        "quorum": 2,
    }
    body.update(over)
    return client.post("/chama", json=body, headers=headers)


def _admins(db: Session) -> list:
    return [make_user(db, ["chama_admin"], f"075610000{i}", f"Admin{i} Juma") for i in (1, 2, 3)]


PHONE_DIGITS = re.compile(r"(?:\+?255|0)[67]\d{8}")


def _no_phones(text: str) -> None:
    assert not PHONE_DIGITS.search(text), text


def test_api_create_chama(client, db: Session) -> None:
    headers = admin_headers(client, db)
    _admins(db)
    r = _create(client, headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["quorum"] == 2
    assert body["admin_count"] == 3
    assert body["pool_balance"] == {"amount": 0, "currency": "TZS"}
    assert body["members"] == []
    _no_phones(r.text)
    assert _create(client, headers).json()["detail"] == "A Chama with that name already exists"
    assert _create(client, headers).status_code == 409


@pytest.mark.parametrize(
    ("over", "code", "detail"),
    [
        ({"quorum": 3}, 422, "Quorum must be at least 2 and at most the number of admins minus 1"),
        (
            {"admin_phones": ["0756100001", "0756100002", "0756100009"]},
            404,
            "No user with that phone",
        ),
        ({"admin_phones": ["0756100001", "0756100002", "0756100002"]}, 422, None),
        ({"admin_phones": ["0756100001", "0756100002", "0713777777"]}, 422, None),
    ],
)
def test_api_create_refusals(client, db: Session, over, code, detail) -> None:
    headers = admin_headers(client, db)
    _admins(db)
    make_user(db, ["chama_member"], "0713777777")
    r = _create(client, headers, **over)
    assert r.status_code == code, r.text
    if detail:
        assert r.json()["detail"] == detail


def test_api_only_platform_admin_creates(client, db: Session) -> None:
    _admins(db)
    _, headers = user_headers(client, db, ["chama_admin"], "0756200001")
    assert _create(client, headers).status_code == 403


def test_api_admins_and_quorum(client, db: Session) -> None:
    headers = admin_headers(client, db)
    _admins(db)
    chama_id = _create(client, headers).json()["id"]
    make_user(db, ["chama_admin"], "0756100004")
    r = client.post(f"/chama/{chama_id}/admins", json={"phone": "0756100004"}, headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["admin_count"] == 4
    r = client.post(f"/chama/{chama_id}/admins", json={"phone": "0756100004"}, headers=headers)
    assert (r.status_code, r.json()["detail"]) == (409, "Already an admin")
    r = client.post(f"/chama/{chama_id}/quorum", json={"quorum": 3}, headers=headers)
    assert r.status_code == 200
    assert r.json()["quorum"] == 3
    user_id = r.json()["admins"][0]["user_id"]
    r = client.post(f"/chama/{chama_id}/admins/{user_id}/remove", json={}, headers=headers)
    assert r.status_code == 409
    assert r.json()["detail"] == "Removing this admin would make the quorum unreachable"
    r = client.post(f"/chama/{chama_id}/quorum", json={"quorum": 4}, headers=headers)
    assert r.status_code == 422
    _no_phones(r.text)


def test_api_members(client, db: Session) -> None:
    platform = admin_headers(client, db)
    admins = _admins(db)
    chama_id = _create(client, platform).json()["id"]
    admin = headers_for(client, admins[0])
    make_user(db, ["chama_member"], "0713100001", "Mwajuma Said")
    r = client.post(f"/chama/{chama_id}/members", json={"phone": "0713100001"}, headers=admin)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["member_count"] == 1
    assert body["members"][0]["name"] == "Mwajuma Said"
    assert body["members"][0]["contribution"]["amount"] == 0
    _no_phones(r.text)
    r = client.post(f"/chama/{chama_id}/members", json={"phone": "0713100001"}, headers=admin)
    assert (r.status_code, r.json()["detail"]) == (409, "Already a member")
    make_tenant(db, "0713100002")
    r = client.post(f"/chama/{chama_id}/members", json={"phone": "0713100002"}, headers=admin)
    assert r.status_code == 422
    assert r.json()["detail"] == "Member must have the chama_member or chama_admin role"

    member_id = body["members"][0]["user_id"]
    r = client.post(f"/chama/{chama_id}/members/{member_id}/remove", json={}, headers=admin)
    assert r.status_code == 200
    assert r.json()["member_count"] == 0
    assert r.json()["members"][0]["removed_at"] is not None
    r = client.post(f"/chama/{chama_id}/members/{member_id}/remove", json={}, headers=admin)
    assert r.status_code == 404


def test_api_membership_refused_for_non_admins(client, db: Session) -> None:
    platform = admin_headers(client, db)
    admins = _admins(db)
    chama_id = _create(client, platform).json()["id"]
    member, member_headers = user_headers(client, db, ["chama_member"], "0713200001")
    client.post(
        f"/chama/{chama_id}/members",
        json={"phone": "0713200001"},
        headers=headers_for(client, admins[0]),
    )
    make_user(db, ["chama_member"], "0713200002")
    body = {"phone": "0713200002"}
    # a member can see the Chama but cannot manage it
    r = client.post(f"/chama/{chama_id}/members", json=body, headers=member_headers)
    assert r.status_code == 403
    # another Chama's admin and a tenant cannot even see it
    other, _ = make_chama(db, name="Other Group", seed=5)
    r = client.post(
        f"/chama/{chama_id}/members", json=body, headers=headers_for(client, other.admins[0].user)
    )
    assert r.status_code == 404
    _, tenant = user_headers(client, db, ["tenant"], "0713200003")
    assert client.post(f"/chama/{chama_id}/members", json=body, headers=tenant).status_code == 404
    assert client.get(f"/chama/{chama_id}", headers=tenant).status_code == 404
    assert ledger_service is not None
