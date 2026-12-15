from sqlalchemy.exc import OperationalError

from app.db.session import get_db
from app.main import create_app


def test_health_ok(client) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "database": "ok"}


def test_health_degraded_when_database_unreachable() -> None:
    from fastapi.testclient import TestClient

    class DeadSession:
        def execute(self, *_a, **_kw):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    app = create_app()
    app.dependency_overrides[get_db] = lambda: DeadSession()
    with TestClient(app) as c:
        r = c.get("/health")
    assert r.status_code == 503
    assert r.json() == {"status": "degraded", "database": "unavailable"}
