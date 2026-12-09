from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from tests.conftest import ALLOWED_ORIGIN, sqlite_url


def test_health_is_public_and_uses_the_success_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {
        "success": True,
        "data": {"status": "ok", "database": "ok"},
        "message": "OK",
        "meta": {},
    }


def test_health_is_503_without_internals_when_the_database_is_unreachable(
    tmp_path: Path,
) -> None:
    # A directory is not a database file, so SQLite cannot open it.
    settings = Settings(_env_file=None, database_url=sqlite_url(tmp_path))
    client = TestClient(create_app(settings), raise_server_exceptions=False)

    response = client.get("/api/v1/health")

    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "DATABASE_UNAVAILABLE",
        "message": "The database is unavailable.",
        "details": [{"field": "database", "message": "unreachable"}],
    }
    assert tmp_path.name not in response.text


def test_health_is_documented_in_openapi(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]

    assert "/api/v1/health" in paths


def test_cors_allows_the_configured_origin(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"Origin": ALLOWED_ORIGIN})

    assert response.headers["access-control-allow-origin"] == ALLOWED_ORIGIN


def test_cors_ignores_other_origins(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"Origin": "http://evil.example"})

    assert "access-control-allow-origin" not in response.headers
