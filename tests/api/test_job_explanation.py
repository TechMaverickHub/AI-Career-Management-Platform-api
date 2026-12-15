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

JOBS = "/api/v1/jobs"
RUNS = "/api/v1/assistant/runs"
JOB_BODY: dict[str, Any] = {
    "title": "Senior AI Engineer",
    "company_name": "Acme",
    "description": "Build RAG services in Python with LangGraph, deployed on Kubernetes.",
    "location": "Bengaluru, India",
    "experience_min": 3,
    "experience_max": 6,
    "salary_min": 2_500_000,
    "salary_max": 3_100_000,
    "salary_type": "annual",
}
EXPLANATION = "A strong match: Python and LangGraph fit, Kubernetes is the gap to close."
REPLY = json.dumps(
    {
        "explanation": EXPLANATION,
        "matched_skills_cited": ["Python", "LangGraph"],
        "missing_skills_cited": ["Kubernetes"],
    }
)


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "RETRY_DELAY_SECONDS", 0)


@pytest.fixture
def groq(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["groq"]


@pytest.fixture
def scored_job(client: TestClient, auth_headers: dict[str, str]) -> dict[str, Any]:
    profile = {
        "target_roles": ["AI Engineer"],
        "experience_years": 4,
        "expected_salary": 3_100_000,
    }
    assert (
        client.put("/api/v1/career-profile", headers=auth_headers, json=profile).status_code == 200
    )
    for name in ("Python", "LangGraph"):
        client.post("/api/v1/skills", headers=auth_headers, json={"name": name})
    job_id = client.post(f"{JOBS}/import", headers=auth_headers, json=JOB_BODY).json()["data"]["id"]
    return client.post(f"{JOBS}/{job_id}/evaluate", headers=auth_headers).json()["data"]


def _explain(client: TestClient, headers: dict[str, str], job_id: str) -> Any:
    return client.post(f"{JOBS}/{job_id}/explain", headers=headers)


def test_explain_needs_authentication(client: TestClient) -> None:
    assert client.post(f"{JOBS}/x/explain").status_code == 401


def test_unknown_or_unscored_jobs_cannot_be_explained(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    job_id = client.post(f"{JOBS}/import", headers=auth_headers, json=JOB_BODY).json()["data"]["id"]

    unscored = _explain(client, auth_headers, job_id)

    assert _explain(client, auth_headers, "missing").status_code == 404
    assert unscored.status_code == 409
    assert unscored.json()["error"]["details"][0]["field"] == "job_id"
    assert groq.requests == []  # no LLM call without a score


def test_the_explanation_is_stored_and_the_score_is_unchanged(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, scored_job: dict[str, Any]
) -> None:
    groq.script = [REPLY]

    response = _explain(client, auth_headers, scored_job["job_id"])

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["score"]["explanation"] == EXPLANATION
    unchanged = {k: v for k, v in data["score"].items() if k != "explanation"}
    assert unchanged == {k: v for k, v in scored_job.items() if k != "explanation"}
    detail = client.get(f"{JOBS}/{scored_job['job_id']}", headers=auth_headers).json()["data"]
    assert detail["latest_match"]["explanation"] == EXPLANATION
    facts = groq.requests[0].user
    assert '"matched_skills": ["LangGraph", "Python"]' in facts
    assert "3100000" not in facts and "Kubernetes." not in facts  # no salary, no description


def test_the_explanation_is_an_audited_agent_run(
    client: TestClient,
    auth_headers: dict[str, str],
    groq: FakeProvider,
    scored_job: dict[str, Any],
    db_session: Session,
) -> None:
    groq.script = [REPLY]

    run_id = _explain(client, auth_headers, scored_job["job_id"]).json()["data"]["run_id"]

    run = client.get(f"{RUNS}/{run_id}", headers=auth_headers).json()["data"]
    assert (run["agent_name"], run["workflow_name"], run["status"]) == (
        "job_matching",
        "match_explanation",
        "completed",
    )
    assert (run["provider"], run["prompt_version"]) == ("groq", "match_explanation/v1")
    assert [log["event_type"] for log in run["audit_logs"]] == ["step.explain", "run.completed"]
    assert run["audit_logs"][0]["metadata"] == {"matched_cited": 2, "missing_cited": 1}
    assert run["audit_logs"][-1]["sanitized_output_reference"] == (
        f"job_match_scores:{scored_job['id']}"
    )
    event = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "job.explained")
    ).one()
    assert event.event_metadata == {
        "score_id": scored_job["id"],
        "run_id": run_id,
        "provider": "groq",
    }
    assert "Kubernetes" not in f"{event.summary} {event.event_metadata}"


def test_an_invented_claim_is_retried_then_accepted(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, scored_job: dict[str, Any]
) -> None:
    invented = json.dumps(
        {
            "explanation": "You score 97 thanks to Rust.",
            "matched_skills_cited": ["Rust"],
            "missing_skills_cited": [],
        }
    )
    groq.script = [invented, REPLY]

    response = _explain(client, auth_headers, scored_job["job_id"])

    assert response.json()["data"]["score"]["explanation"] == EXPLANATION
    assert len(groq.requests) == 2


def test_a_failure_keeps_the_previous_explanation(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, scored_job: dict[str, Any]
) -> None:
    groq.script = [REPLY]
    _explain(client, auth_headers, scored_job["job_id"])
    groq.script = [ProviderError("quota", "limit")]

    failed = _explain(client, auth_headers, scored_job["job_id"])

    assert failed.status_code == 503
    error = failed.json()["error"]
    assert error["code"] == "PROVIDER_QUOTA_EXCEEDED"
    run_id = error["details"][-1]["message"]
    run = client.get(f"{RUNS}/{run_id}", headers=auth_headers).json()["data"]
    assert (run["status"], run["error_summary"]) == ("failed", "PROVIDER_QUOTA_EXCEEDED")
    detail = client.get(f"{JOBS}/{scored_job['job_id']}", headers=auth_headers).json()["data"]
    assert detail["latest_match"]["explanation"] == EXPLANATION


def test_a_new_evaluation_starts_without_an_explanation(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, scored_job: dict[str, Any]
) -> None:
    groq.script = [REPLY]
    _explain(client, auth_headers, scored_job["job_id"])

    again = client.post(f"{JOBS}/{scored_job['job_id']}/evaluate", headers=auth_headers)

    assert again.json()["data"]["explanation"] is None
