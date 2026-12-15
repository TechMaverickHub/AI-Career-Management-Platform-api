import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.llm.errors import ProviderError
from app.models.audit import AuditEvent
from app.services import llm_service
from tests.fakes import FakeProvider

INTERVIEWS = "/api/v1/interviews"
RUNS = "/api/v1/assistant/runs"
DESCRIPTION = "Build RAG services in Python with LangGraph. Mail jobs@acme.example to apply."
REPLY = json.dumps(
    {
        "focus_areas": [{"topic": "Retrieval", "reason": "The job builds RAG.", "skill": "RAG"}],
        "questions": [
            {"question": f"Question {n}?", "kind": "technical", "tips": "Be concrete."}
            for n in range(3)
        ],
        "questions_to_ask": ["How is the team organised?"],
    }
)
NOTES = "Interviewer Priya liked my answer"


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "RETRY_DELAY_SECONDS", 0)


@pytest.fixture
def groq(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["groq"]


def _interview(client: TestClient, headers: dict[str, str], with_job: bool = True) -> str:
    if with_job:
        job = {"title": "AI Engineer", "company_name": "Acme", "description": DESCRIPTION}
        job_id = client.post("/api/v1/jobs/import", headers=headers, json=job).json()["data"]["id"]
        client.post(f"/api/v1/jobs/{job_id}/evaluate", headers=headers)
        body: dict[str, Any] = {"job_id": job_id, "notes": "private application note"}
    else:
        body = {"company_name": "Beta", "role": "Data Engineer"}
    application = client.post("/api/v1/applications", headers=headers, json=body)
    assert application.status_code == 201, application.text
    interview = client.post(
        INTERVIEWS,
        headers=headers,
        json={
            "application_id": application.json()["data"]["id"],
            "round": 1,
            "interview_type": "technical",
            "feedback": NOTES,
            "strengths": ["Explained Priya's question well"],
        },
    )
    assert interview.status_code == 201, interview.text
    return interview.json()["data"]["id"]


def _prepare(client: TestClient, headers: dict[str, str], interview_id: str) -> Any:
    return client.post(f"{INTERVIEWS}/{interview_id}/prepare", headers=headers)


@pytest.mark.parametrize(
    ("method", "path"),
    [("post", f"{INTERVIEWS}/x/prepare"), ("get", f"{INTERVIEWS}/x/preparation")],
)
def test_preparation_needs_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def test_unknown_interview(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    assert _prepare(client, auth_headers, "missing").status_code == 404
    assert client.get(f"{INTERVIEWS}/missing/preparation", headers=auth_headers).status_code == 404
    assert groq.requests == []


def test_preparation_is_generated_stored_and_read_back(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    client.post("/api/v1/skills", headers=auth_headers, json={"name": "Python"})
    interview_id = _interview(client, auth_headers)
    assert (
        client.get(f"{INTERVIEWS}/{interview_id}/preparation", headers=auth_headers).status_code
        == 404
    )
    groq.script = [REPLY]

    response = _prepare(client, auth_headers, interview_id)

    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["focus_areas"][0]["skill"] == "RAG"
    assert len(data["questions"]) == 3
    stored = client.get(f"{INTERVIEWS}/{interview_id}/preparation", headers=auth_headers)
    assert stored.json()["data"] == data
    facts = groq.requests[0].user
    assert "Build RAG services in Python" in facts  # the description is sent ...
    assert "jobs@acme.example" not in facts  # ... sanitized
    assert '"your_skills": [{"name": "Python", "verified": false}]' in facts
    for private in ("Priya", "private application note"):
        assert private not in facts  # interview and application notes never leave


def test_an_interview_without_a_job(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    interview_id = _interview(client, auth_headers, with_job=False)
    no_skill = json.loads(REPLY)
    no_skill["focus_areas"][0]["skill"] = None
    groq.script = [json.dumps(no_skill)]

    assert _prepare(client, auth_headers, interview_id).status_code == 201
    assert '"job"' not in groq.requests[0].user


def test_an_unknown_skill_is_retried(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    interview_id = _interview(client, auth_headers)
    invented = json.loads(REPLY)
    invented["focus_areas"][0]["skill"] = "Haskell"
    groq.script = [json.dumps(invented), REPLY]

    assert _prepare(client, auth_headers, interview_id).status_code == 201
    assert len(groq.requests) == 2


def test_preparation_is_an_audited_run(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, db_session: Session
) -> None:
    interview_id = _interview(client, auth_headers)
    groq.script = [REPLY]
    data = _prepare(client, auth_headers, interview_id).json()["data"]

    run = client.get(f"{RUNS}/{data['agent_run_id']}", headers=auth_headers).json()["data"]

    assert (run["agent_name"], run["workflow_name"], run["status"]) == (
        "interview",
        "preparation",
        "completed",
    )
    assert run["prompt_version"] == "interview_preparation/v1"
    assert [log["event_type"] for log in run["audit_logs"]] == ["step.prepare", "run.completed"]
    assert "job" in run["audit_logs"][0]["sources"]
    event = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "interview.prepared")
    ).one()
    assert event.event_metadata == {"preparation_id": data["id"], "run_id": run["id"]}


def test_a_failure_keeps_the_previous_preparation(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    interview_id = _interview(client, auth_headers)
    groq.script = [REPLY]
    first = _prepare(client, auth_headers, interview_id).json()["data"]
    groq.script = [ProviderError("quota", "limit")]

    failed = _prepare(client, auth_headers, interview_id)

    assert failed.status_code == 503
    assert failed.json()["error"]["details"][-1]["field"] == "run_id"
    stored = client.get(f"{INTERVIEWS}/{interview_id}/preparation", headers=auth_headers)
    assert stored.json()["data"]["id"] == first["id"]
