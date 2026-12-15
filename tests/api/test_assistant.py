import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langsmith.run_helpers import get_tracing_context
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.llm.base import LLMRequest, LLMResponse
from app.integrations.llm.errors import ProviderError
from app.models.agent import AgentAuditLog
from app.services import llm_service
from tests.fakes import FakeProvider

CHAT = "/api/v1/assistant/chat"
CONVERSATIONS = "/api/v1/assistant/conversations"
RUNS = "/api/v1/assistant/runs"
SKILLS = "/api/v1/skills"
PROFILE = "/api/v1/career-profile"
REPLY = json.dumps({"answer": "Python is your strongest skill.", "sources": ["skills"]})
NO_MEMORIES = json.dumps({"memories": []})  # the extraction reply for first-person messages


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "RETRY_DELAY_SECONDS", 0)


@pytest.fixture
def groq(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["groq"]


@pytest.fixture
def ollama(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["ollama"]


def _chat(client: TestClient, headers: dict[str, str], message: str, **body: Any) -> Any:
    return client.post(CHAT, headers=headers, json={"message": message, **body})


def _add_skill(client: TestClient, headers: dict[str, str], name: str = "Python") -> None:
    assert client.post(SKILLS, headers=headers, json={"name": name}).status_code == 201


@pytest.mark.parametrize(
    ("method", "path"),
    [("post", CHAT), ("get", CONVERSATIONS), ("get", f"{CONVERSATIONS}/x"), ("get", f"{RUNS}/x")],
)
def test_assistant_needs_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def test_chat_answers_from_context(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    _add_skill(client, auth_headers)
    groq.script = [REPLY, NO_MEMORIES]

    response = _chat(client, auth_headers, "Which of my skills are strongest?")

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert (data["intent"], data["sources"]) == ("skills", ["skills"])
    assert data["message"]["role"] == "assistant"
    assert data["message"]["content"] == "Python is your strongest skill."
    assert data["pending_approvals"] == []
    request = groq.requests[0]
    assert request.schema_name == "AssistantAnswer"
    assert '"name": "Python"' in request.user


def test_only_sanitized_question_and_context_leave(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    profile = {
        "target_roles": ["AI Engineer"],
        "expected_salary": 3_456_789,
        "current_salary": 2_345_678,
        "career_goals": "Lead an AI team; reach me at me@example.com",
    }
    assert client.put(PROFILE, headers=auth_headers, json=profile).status_code == 200
    groq.script = [
        json.dumps({"answer": "a", "sources": []}),
        json.dumps({"answer": "b", "sources": []}),
    ]
    _chat(client, auth_headers, "First question, call 98765 43210")

    _chat(client, auth_headers, "Second question")

    first, second = (r.user for r in groq.requests)
    assert "98765" not in first and "[phone]" in first
    assert "me@example.com" not in first and "[email]" in first
    assert "3456789" not in first and "2345678" not in first  # salaries never leave
    assert "AI Engineer" in first
    assert "First question" not in second  # history stays local


def test_a_conversation_continues_and_is_listed(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [
        json.dumps({"answer": "one", "sources": []}),
        NO_MEMORIES,
        json.dumps({"answer": "two", "sources": []}),
    ]
    first = _chat(client, auth_headers, "  How   is my search going? ").json()["data"]
    _chat(client, auth_headers, "And now?", conversation_id=first["conversation_id"])

    listed = client.get(CONVERSATIONS, headers=auth_headers).json()
    detail = client.get(f"{CONVERSATIONS}/{first['conversation_id']}", headers=auth_headers)

    assert listed["meta"]["total"] == 1
    assert listed["data"][0]["title"] == "How is my search going?"
    assert listed["data"][0]["message_count"] == 4
    messages = detail.json()["data"]["messages"]
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "How   is my search going?"),
        ("assistant", "one"),
        ("user", "And now?"),
        ("assistant", "two"),
    ]


def test_chat_validates_input(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert _chat(client, auth_headers, "   ").status_code == 422
    assert _chat(client, auth_headers, "x" * 4001).status_code == 422
    assert (
        client.post(CHAT, headers=auth_headers, json={"message": "x", "extra": 1}).status_code
        == 422
    )
    missing = _chat(client, auth_headers, "Hello", conversation_id="missing")
    assert missing.status_code == 404


def test_run_records_every_step_without_text(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    _add_skill(client, auth_headers)
    groq.script = [REPLY, NO_MEMORIES]
    chat = _chat(client, auth_headers, "Which skills should I show?").json()["data"]

    run = client.get(f"{RUNS}/{chat['run_id']}", headers=auth_headers).json()["data"]

    assert (run["status"], run["provider"], run["model"]) == (
        "completed",
        "groq",
        "openai/gpt-oss-20b",
    )
    assert (run["prompt_version"], run["intent"], run["workflow_name"]) == (
        "assistant_answer/v2",
        "skills",
        "assistant_chat",
    )
    events = [log["event_type"] for log in run["audit_logs"]]
    assert events == [
        "run.started",
        "node.classify_intent",
        "node.gather_context",
        "node.answer",
        "node.extract_memory",
        "run.completed",
    ]
    logs = {log["event_type"]: log for log in run["audit_logs"]}
    assert logs["run.completed"]["sanitized_output_reference"] == (
        f"conversation_messages:{chat['message']['id']}"
    )
    assert logs["node.answer"]["validation_result"] == {"valid": True, "model": "AssistantAnswer"}
    assert logs["node.answer"]["sources"] == ["skills"]
    assert "Python is your strongest" not in json.dumps(run)
    assert "Which skills" not in json.dumps(run)


def test_an_unsupported_source_falls_back(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, ollama: FakeProvider
) -> None:
    _add_skill(client, auth_headers)
    invented = json.dumps({"answer": "Your salary is low.", "sources": ["salary"]})
    groq.script = [invented, invented]
    ollama.script = [REPLY]

    data = _chat(client, auth_headers, "Which skills matter?").json()["data"]
    run = client.get(f"{RUNS}/{data['run_id']}", headers=auth_headers).json()["data"]

    assert data["message"]["content"] == "Python is your strongest skill."
    assert run["provider"] == "ollama"


def test_provider_failure_keeps_the_question_and_the_failed_run(
    client: TestClient,
    auth_headers: dict[str, str],
    groq: FakeProvider,
    ollama: FakeProvider,
    db_session: Session,
) -> None:
    down = ProviderError("unavailable", "down")
    groq.script, ollama.script = [down, down], [down, down]

    response = _chat(client, auth_headers, "Anything?")

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "PROVIDER_UNAVAILABLE"
    run_id = error["details"][-1]["message"]
    assert error["details"][-1]["field"] == "run_id"
    run = client.get(f"{RUNS}/{run_id}", headers=auth_headers).json()["data"]
    assert (run["status"], run["error_summary"]) == ("failed", "PROVIDER_UNAVAILABLE")
    assert run["intent"] == "general"  # known before the failure, so it is kept
    assert run["audit_logs"][-1]["event_type"] == "run.failed"
    conversation = client.get(CONVERSATIONS, headers=auth_headers).json()["data"][0]
    assert conversation["message_count"] == 1  # the question, no reply


def test_quota_stops_with_its_own_code(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, ollama: FakeProvider
) -> None:
    groq.script = [ProviderError("quota", "limit")]

    response = _chat(client, auth_headers, "Anything?")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_QUOTA_EXCEEDED"
    assert ollama.requests == []


def test_an_unexpected_error_fails_the_run(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    # The default fakes have no scripted reply, so generate() raises IndexError.
    response = _chat(client, auth_headers, "Anything?")

    assert response.status_code == 500
    failed = db_session.scalars(
        select(AgentAuditLog).where(AgentAuditLog.event_type == "run.failed")
    ).one()
    assert failed.event_metadata == {"error_code": "INTERNAL_ERROR"}


class _TracingProbe(FakeProvider):
    def generate(self, request: LLMRequest) -> LLMResponse:
        self.tracing_enabled = get_tracing_context()["enabled"]
        return super().generate(request)


def test_langsmith_tracing_is_off_even_when_the_environment_enables_it(
    app: FastAPI, client: TestClient, auth_headers: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    probe = _TracingProbe("groq", script=[json.dumps({"answer": "a", "sources": []})])
    app.state.llm_providers = {**app.state.llm_providers, "groq": probe}

    assert _chat(client, auth_headers, "Hello").status_code == 200
    assert probe.tracing_enabled is False


def test_unknown_ids_are_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert client.get(f"{CONVERSATIONS}/missing", headers=auth_headers).status_code == 404
    assert client.get(f"{RUNS}/missing", headers=auth_headers).status_code == 404
