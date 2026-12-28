from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.integrations.llm.errors import ProviderError
from app.integrations.llm.prompts import Prompt
from app.schemas.settings import SettingsUpdate
from app.services import llm_log_service, llm_service, settings_service
from tests.fakes import FakeProvider

CALLS = "/api/v1/dashboard/llm-calls"
PROMPT = Prompt("demo", "v1", "Reply in JSON.", "Goals: $goals")


class Answer(BaseModel):
    text: str


def _call(session: Session, app: FastAPI, *script: str | ProviderError) -> None:
    provider: FakeProvider = app.state.llm_providers["groq"]
    provider.script = list(script)
    llm_service.generate_structured(
        session, app.state.llm_providers, PROMPT, {"goals": "me@example.com"}, Answer
    )


def _enable(session: Session) -> None:
    settings_service.update(session, SettingsUpdate(call_log_enabled=True))


def _list(client: TestClient, headers: dict[str, str], query: str = "") -> list[dict]:
    return client.get(CALLS + query, headers=headers).json()["data"]


def test_nothing_is_kept_until_switched_on(
    app: FastAPI, client: TestClient, db_session: Session, auth_headers: dict[str, str]
) -> None:
    _call(db_session, app, '{"text": "hi"}')

    assert _list(client, auth_headers) == []


def test_every_attempt_is_kept_with_request_reply_and_error(
    app: FastAPI, client: TestClient, db_session: Session, auth_headers: dict[str, str]
) -> None:
    _enable(db_session)

    _call(db_session, app, '{"wrong": 1}', '{"text": "hi"}')

    listed = _list(client, auth_headers)
    assert [(c["outcome"], c["attempt"]) for c in listed] == [("ok", 2), ("invalid_output", 1)]
    assert "user_text" not in listed[0]
    [failed] = _list(client, auth_headers, "?failed_only=true")
    detail = client.get(f"{CALLS}/{failed['id']}", headers=auth_headers).json()["data"]
    assert (detail["system_text"], detail["user_text"]) == ("Reply in JSON.", "Goals: [email]")
    assert detail["http_status"] == 200
    assert "text" in detail["error_detail"]


def test_a_provider_error_keeps_status_and_body(
    app: FastAPI, client: TestClient, db_session: Session, auth_headers: dict[str, str]
) -> None:
    _enable(db_session)
    error = ProviderError("rejected", "groq rejected it (400).", status=400, body="bad model")
    app.state.llm_providers["ollama"].script = ['{"text": "hi"}']

    _call(db_session, app, error)

    [failed] = _list(client, auth_headers, "?failed_only=true")
    detail = client.get(f"{CALLS}/{failed['id']}", headers=auth_headers).json()["data"]
    assert (detail["http_status"], detail["response_body"]) == (400, "bad model")
    assert detail["error_detail"] == "groq rejected it (400)."


def test_old_rows_are_dropped_and_long_text_is_cut(
    app: FastAPI, client: TestClient, db_session: Session, auth_headers: dict[str, str], monkeypatch
) -> None:
    monkeypatch.setattr(llm_log_service, "MAX_ROWS", 2)
    monkeypatch.setattr(llm_log_service, "MAX_TEXT", 5)
    _enable(db_session)

    for _ in range(3):
        _call(db_session, app, '{"text": "hi"}')

    listed = _list(client, auth_headers)
    assert len(listed) == 2
    detail = client.get(f"{CALLS}/{listed[0]['id']}", headers=auth_headers).json()["data"]
    assert detail["system_text"] == "Reply" + llm_log_service.CUT_MARK


def test_clear_and_not_found(
    app: FastAPI, client: TestClient, db_session: Session, auth_headers: dict[str, str]
) -> None:
    _enable(db_session)
    _call(db_session, app, '{"text": "hi"}')

    cleared = client.delete(CALLS, headers=auth_headers).json()["data"]

    assert cleared == {"deleted": 1}
    assert _list(client, auth_headers) == []
    assert client.get(f"{CALLS}/missing", headers=auth_headers).status_code == 404


def test_the_log_needs_authentication(client: TestClient) -> None:
    assert client.get(CALLS).status_code == 401
    assert client.get(f"{CALLS}/x").status_code == 401
    assert client.delete(CALLS).status_code == 401
