from sqlalchemy.orm import Session

from app.services.users import grant_role
from tests.conftest import bearer, login_token, register


def test_admin_check_requires_authentication(client) -> None:
    assert client.get("/auth/admin-check").status_code == 401


def test_tenant_is_forbidden(client) -> None:
    register(client)
    r = client.get("/auth/admin-check", headers=bearer(login_token(client)))
    assert r.status_code == 403
    assert r.json()["detail"] == "Forbidden"


def test_platform_admin_is_allowed_and_grant_applies_to_existing_token(client, db: Session) -> None:
    register(client)
    token = login_token(client)
    grant_role(db, phone="0712345678", role="platform_admin")
    # Roles are loaded per request, so the grant applies without re-login.
    r = client.get("/auth/admin-check", headers=bearer(token))
    assert r.status_code == 200
    assert r.json() == {"ok": True}
    me = client.get("/auth/me", headers=bearer(token)).json()
    assert me["roles"] == ["tenant", "platform_admin"]
