import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core.exceptions import AppError


class Credentials(BaseModel):
    username: str
    password: str = Field(min_length=12)


@pytest.fixture
def probe_client(app: FastAPI) -> TestClient:
    """The app plus throwaway routes that trigger each kind of failure."""

    @app.post("/probe/validate")
    def validate(body: Credentials) -> dict[str, str]:
        return {"username": body.username}

    @app.get("/probe/app-error")
    def app_error() -> None:
        raise AppError("CONFLICT", "Already exists.", status_code=409)

    @app.get("/probe/crash")
    def crash() -> None:
        raise RuntimeError("database password is hunter2")

    return TestClient(app, raise_server_exceptions=False)


def test_validation_error_lists_fields_without_echoing_input(probe_client: TestClient) -> None:
    response = probe_client.post("/probe/validate", json={"password": "hunter2"})

    assert response.status_code == 422
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    fields = {detail["field"] for detail in body["error"]["details"]}
    assert fields == {"body.username", "body.password"}
    assert "hunter2" not in response.text


def test_app_error_keeps_its_code_and_status(probe_client: TestClient) -> None:
    response = probe_client.get("/probe/app-error")

    assert response.status_code == 409
    assert response.json() == {
        "success": False,
        "error": {"code": "CONFLICT", "message": "Already exists.", "details": []},
    }


def test_unknown_route_is_a_404_envelope(probe_client: TestClient) -> None:
    response = probe_client.get("/api/v1/nothing-here")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_wrong_method_is_a_405_envelope_with_allow_header(probe_client: TestClient) -> None:
    response = probe_client.delete("/api/v1/health")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "METHOD_NOT_ALLOWED"
    assert "GET" in response.headers["allow"]


def test_unhandled_error_hides_internals(probe_client: TestClient) -> None:
    response = probe_client.get("/probe/crash")

    assert response.status_code == 500
    assert response.json()["error"] == {
        "code": "INTERNAL_ERROR",
        "message": "An unexpected error occurred.",
        "details": [],
    }
    assert "hunter2" not in response.text
    assert "RuntimeError" not in response.text
    assert response.headers["x-request-id"]
