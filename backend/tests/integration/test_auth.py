from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import User
from tests.conftest import bearer, login_token, register

GENERIC_401 = "Invalid phone number or password"


def test_register_creates_user_with_normalized_phone(client) -> None:
    r = register(client, phone="0712 345 678")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["phone"] == "+255712345678"
    assert body["roles"] == ["tenant"]
    assert body["full_name"] == "Amina Juma"
    assert body["is_active"] is True
    assert "password" not in body and "password_hash" not in body


def test_password_is_stored_hashed(client, db: Session) -> None:
    register(client)
    user = db.scalars(select(User)).one()
    assert user.password_hash != "password123"
    assert user.password_hash.startswith("$argon2id$")


def test_duplicate_phone_in_other_format_is_rejected(client) -> None:
    assert register(client, phone="0712345678").status_code == 201
    r = register(client, phone="+255 712 345 678")
    assert r.status_code == 409
    assert r.json()["detail"] == "Phone number already registered"


def test_register_validation_errors(client) -> None:
    assert register(client, password="short").status_code == 422
    assert register(client, password="x" * 129).status_code == 422
    assert register(client, phone="+254712345678").status_code == 422
    assert register(client, full_name=" A ").status_code == 422


def test_register_rejects_elevated_roles(client) -> None:
    for role in ("lender", "chama_admin", "platform_admin", "superuser"):
        assert register(client, phone="0712345678", role=role).status_code == 422


def test_login_with_any_accepted_format(client) -> None:
    register(client)
    for phone in ("0712345678", "255712345678", "+255712345678", "+255 712-345-678"):
        r = client.post("/auth/login", json={"phone": phone, "password": "password123"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["token_type"] == "bearer"
        assert body["expires_in"] == 3600
        assert body["access_token"]


def test_login_failures_are_generic(client) -> None:
    register(client)
    cases = [
        {"phone": "0712345678", "password": "wrong-password"},
        {"phone": "0799999999", "password": "password123"},  # unknown number
        {"phone": "not-a-phone", "password": "password123"},  # malformed number
    ]
    for body in cases:
        r = client.post("/auth/login", json=body)
        assert r.status_code == 401
        assert r.json()["detail"] == GENERIC_401


def test_me_requires_valid_token(client) -> None:
    register(client)
    token = login_token(client)

    r = client.get("/auth/me", headers=bearer(token))
    assert r.status_code == 200
    assert r.json()["phone"] == "+255712345678"

    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers=bearer("garbage")).status_code == 401


def test_inactive_user_cannot_login_or_use_token(client, db: Session) -> None:
    register(client)
    token = login_token(client)
    db.execute(update(User).values(is_active=False))
    db.flush()

    assert client.get("/auth/me", headers=bearer(token)).status_code == 401
    r = client.post("/auth/login", json={"phone": "0712345678", "password": "password123"})
    assert r.status_code == 401
    assert r.json()["detail"] == GENERIC_401
