import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.llm.errors import ProviderError
from app.models.audit import AuditEvent
from app.models.question_attempt import QuestionAttempt
from tests.fakes import FakeProvider

API = "/api/v1"
FEEDBACK = {
    "missed_points": ["Say why one lock is used."],
    "explanation_feedback": "Start with the conclusion.",
    "follow_up": "Why does that matter for CPU work?",
}
ANSWER = "Only one thread runs at once. Mail me at jane@example.com."


@pytest.fixture
def groq(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["groq"]


def _post(client: TestClient, headers: dict[str, str], path: str, body: dict[str, Any]) -> Any:
    response = client.post(f"{API}{path}", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _question(client: TestClient, headers: dict[str, str], **body: Any) -> str:
    return _post(client, headers, "/questions", {"question": "What is the GIL?"} | body)["id"]


def _attempt(client: TestClient, headers: dict[str, str], question_id: str) -> Any:
    return _post(client, headers, f"/questions/{question_id}/attempts", {"answer": ANSWER})


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/questions/x/attempts"),
        ("get", "/questions/x/attempts"),
        ("patch", "/questions/x/attempts/y"),
        ("get", "/practice/progress"),
    ],
)
def test_practice_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, f"{API}{path}", json={}).status_code == 401


def test_attempt_is_reviewed_rated_and_counted(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, db_session: Session
) -> None:
    groq.script = [json.dumps(FEEDBACK)]
    question_id = _question(client, auth_headers)

    attempt = _attempt(client, auth_headers, question_id)
    assert (attempt["feedback"], attempt["feedback_error"]) == (FEEDBACK, None)
    assert "jane@example.com" not in groq.requests[0].user

    path = f"{API}/questions/{question_id}/attempts"
    rated = client.patch(f"{path}/{attempt['id']}", headers=auth_headers, json={"rating": 4})
    assert rated.json()["data"]["rating"] == 4
    assert client.get(path, headers=auth_headers).json()["meta"]["total"] == 1
    [week] = client.get(f"{API}/practice/progress", headers=auth_headers).json()["data"]
    assert (week["attempts"], week["average_rating"]) == (1, 4.0)
    events = db_session.scalars(select(AuditEvent)).all()
    assert "thread" not in str([(e.summary, e.event_metadata) for e in events])


def test_the_answer_is_kept_when_no_provider_replies(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [ProviderError("quota", "limit")]

    attempt = _attempt(client, auth_headers, _question(client, auth_headers))

    assert attempt["answer"] == ANSWER
    assert (attempt["feedback"], attempt["feedback_error"]) == (None, "PROVIDER_QUOTA_EXCEEDED")


def test_an_invented_number_about_a_project_is_retried(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    invented = FEEDBACK | {"missed_points": ["Mention you cut latency by 90%."]}
    groq.script = [json.dumps(invented), json.dumps(FEEDBACK)]
    project = _post(client, auth_headers, "/projects", {"name": "Ledger", "description": "x"})

    attempt = _attempt(
        client, auth_headers, _question(client, auth_headers, project_id=project["id"])
    )

    assert attempt["feedback"] == FEEDBACK
    assert len(groq.requests) == 2


def test_deleting_a_question_deletes_its_attempts(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, db_session: Session
) -> None:
    groq.script = [json.dumps(FEEDBACK)]
    question_id = _question(client, auth_headers)
    _attempt(client, auth_headers, question_id)

    client.delete(f"{API}/questions/{question_id}", headers=auth_headers)

    assert db_session.scalars(select(QuestionAttempt)).all() == []


def test_an_attempt_is_rated_only_under_its_own_question(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [json.dumps(FEEDBACK)]
    attempt = _attempt(client, auth_headers, _question(client, auth_headers))

    path = f"{API}/questions/other/attempts/{attempt['id']}"
    assert client.patch(path, headers=auth_headers, json={"rating": 3}).status_code == 404


def _follow_up(client: TestClient, headers: dict[str, str], question_id: str, to: str) -> Any:
    return client.post(
        f"{API}/questions/{question_id}/attempts",
        headers=headers,
        json={"answer": "Because of reference counting.", "follow_up_to": to},
    )


def test_follow_ups_are_answered_in_a_chain(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    second = FEEDBACK | {"follow_up": "Why reference counting?"}
    groq.script = [json.dumps(FEEDBACK), json.dumps(second), json.dumps(FEEDBACK)]
    question_id = _question(client, auth_headers, answer="Saved reference.")
    root = _attempt(client, auth_headers, question_id)

    child = _follow_up(client, auth_headers, question_id, root["id"]).json()["data"]
    _follow_up(client, auth_headers, question_id, child["id"])

    assert child["parent_id"] == root["id"]
    facts = json.loads(groq.requests[2].user.split("\n", 1)[1])
    assert facts["question"] == "Why reference counting?"
    assert facts["reference_answer"] is None
    assert [turn["question"] for turn in facts["earlier"]] == [
        "What is the GIL?",
        FEEDBACK["follow_up"],
    ]


def test_only_a_follow_up_of_this_question_can_be_answered(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [json.dumps(FEEDBACK), ProviderError("quota", "limit")]
    question_id = _question(client, auth_headers)
    reviewed = _attempt(client, auth_headers, question_id)
    unreviewed = _attempt(client, auth_headers, question_id)
    other = _question(client, auth_headers)

    assert _follow_up(client, auth_headers, other, reviewed["id"]).status_code == 404
    assert _follow_up(client, auth_headers, question_id, unreviewed["id"]).status_code == 409
