"""POST /scheduled-jobs/{job}/run (task 022): GitHub Actions' trigger for the hosted API."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import create_app
from app.models.audit import AuditEvent
from tests.conftest import make_settings

TOKEN = "job-trigger-token-" * 3
URL = "/api/v1/scheduled-jobs/{}/run"


@pytest.fixture
def settings(database_url: str) -> Settings:
    return make_settings(database_url=database_url, job_trigger_token=TOKEN)


def _run(client: TestClient, job: str, token: str | None = TOKEN):
    headers = {} if token is None else {"X-Job-Token": token}
    return client.post(URL.format(job), headers=headers)


def _events(session: Session, event_type: str) -> list[dict]:
    session.expire_all()
    rows = session.scalars(select(AuditEvent).where(AuditEvent.event_type == event_type))
    return [row.event_metadata for row in rows]


def test_a_job_runs_and_is_audited_like_the_cli(client: TestClient, db_session: Session) -> None:
    response = _run(client, "send-reminders")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "job": "send-reminders",
        "summary": "Reminders added: 0 follow-up, 0 interview.",
    }
    [event] = _events(db_session, "job.completed")
    assert event["job"] == "send-reminders"


def test_a_failing_job_is_a_500_with_its_own_code(client: TestClient, db_session: Session) -> None:
    response = _run(client, "telegram-poll")  # Telegram is not configured in tests

    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "JOB_FAILED" and "not configured" in error["message"]
    assert error["details"] == [{"field": "telegram-poll", "message": "CONFLICT"}]
    [event] = _events(db_session, "job.failed")
    assert (event["job"], event["code"]) == ("telegram-poll", "CONFLICT")


@pytest.mark.parametrize("token", [None, "", "wrong-token-" * 4, TOKEN + "x"])
def test_a_missing_or_wrong_token_is_rejected(
    client: TestClient, db_session: Session, token: str | None
) -> None:
    response = _run(client, "send-reminders", token)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"
    assert _events(db_session, "job.completed") == []


def test_the_users_access_token_is_not_a_job_token(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.post(URL.format("send-reminders"), headers=auth_headers)

    assert response.status_code == 401


def test_an_unknown_job_is_a_validation_error(client: TestClient) -> None:
    assert _run(client, "drop-tables").status_code == 422


def test_the_route_is_off_without_a_configured_token(database_url: str) -> None:
    client = TestClient(create_app(make_settings(database_url=database_url)))

    response = _run(client, "send-reminders")

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "JOB_TRIGGER_DISABLED"


def test_docs_can_be_turned_off(database_url: str) -> None:
    client = TestClient(create_app(make_settings(database_url=database_url, docs_enabled=False)))

    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
    assert client.get("/api/v1/health").status_code == 200
