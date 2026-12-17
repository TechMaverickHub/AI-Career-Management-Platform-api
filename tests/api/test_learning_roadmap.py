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
ROADMAP = "/api/v1/learning/roadmap"
RUNS = "/api/v1/assistant/runs"
JOB: dict[str, Any] = {
    "title": "Senior AI Engineer",
    "company_name": "Acme",
    "description": "Build RAG services in Python with LangGraph, deployed on Kubernetes.",
}
SECOND_JOB: dict[str, Any] = {
    "title": "Platform Engineer",
    "company_name": "Beta",
    "description": "Run Python services on Kubernetes with Docker.",
}
ITEMS = [
    {
        "skill": "Kubernetes",
        "activity": "Deploy a FastAPI service to a local kind cluster",
        "reason": "Both open jobs ask for it.",
        "estimated_hours": 12,
    },
    {
        "skill": "rag",
        "activity": "Build a small retrieval demo over your own notes",
        "reason": "Fits your AI engineering goal.",
        "estimated_hours": 10,
    },
]
REPLY = json.dumps({"items": ITEMS})


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "RETRY_DELAY_SECONDS", 0)


@pytest.fixture
def groq(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["groq"]


def _job(client: TestClient, headers: dict[str, str], body: dict[str, Any]) -> str:
    job_id = client.post(f"{JOBS}/import", headers=headers, json=body).json()["data"]["id"]
    assert client.post(f"{JOBS}/{job_id}/evaluate", headers=headers).status_code == 201
    return job_id


@pytest.fixture
def gaps(client: TestClient, auth_headers: dict[str, str]) -> list[str]:
    profile = {"target_roles": ["AI Engineer"], "career_goals": "Move into AI engineering."}
    assert (
        client.put("/api/v1/career-profile", headers=auth_headers, json=profile).status_code == 200
    )
    for name in ("Python", "LangGraph"):
        client.post("/api/v1/skills", headers=auth_headers, json={"name": name})
    return [_job(client, auth_headers, JOB), _job(client, auth_headers, SECOND_JOB)]


def _generate(client: TestClient, headers: dict[str, str]) -> Any:
    return client.post(f"{ROADMAP}/generate", headers=headers)


def _adopt(client: TestClient, headers: dict[str, str], roadmap_id: str, position: int) -> Any:
    return client.post(f"{ROADMAP}/{roadmap_id}/items/{position}/adopt", headers=headers)


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", ROADMAP), ("post", f"{ROADMAP}/generate"), ("post", f"{ROADMAP}/x/items/1/adopt")],
)
def test_roadmap_needs_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def test_no_gaps_no_roadmap(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    assert client.get(ROADMAP, headers=auth_headers).status_code == 404
    assert _generate(client, auth_headers).status_code == 409
    assert groq.requests == []


def test_a_roadmap_is_planned_from_gaps_and_goals(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, gaps: list[str]
) -> None:
    groq.script = [REPLY]

    response = _generate(client, auth_headers)

    assert response.status_code == 201, response.text
    roadmap = response.json()["data"]
    assert roadmap["gaps"] == [
        {"skill": "Kubernetes", "jobs": 2},
        {"skill": "Docker", "jobs": 1},
        {"skill": "RAG", "jobs": 1},
    ]
    assert [item["skill"] for item in roadmap["items"]] == ["Kubernetes", "RAG"]
    assert all(item["adopted_activity_id"] is None for item in roadmap["items"])
    assert client.get(ROADMAP, headers=auth_headers).json()["data"]["id"] == roadmap["id"]
    facts = groq.requests[0].user
    assert '"target_roles": ["AI Engineer"]' in facts
    assert "Move into AI engineering." in facts
    assert "Build RAG services" not in facts  # job descriptions are not sent


def test_skills_added_since_scoring_are_not_gaps(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, gaps: list[str]
) -> None:
    client.post("/api/v1/skills", headers=auth_headers, json={"name": "kubernetes"})
    groq.script = [json.dumps({"items": [{**ITEMS[1]}]})]

    roadmap = _generate(client, auth_headers).json()["data"]

    assert [gap["skill"] for gap in roadmap["gaps"]] == ["Docker", "RAG"]


def test_closed_jobs_do_not_count(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, gaps: list[str]
) -> None:
    applied = client.post(
        "/api/v1/applications", headers=auth_headers, json={"job_id": gaps[1], "status": "applied"}
    )
    assert applied.status_code == 201  # the job is now "applied": no longer open
    groq.script = [REPLY]

    roadmap = _generate(client, auth_headers).json()["data"]

    assert roadmap["gaps"] == [{"skill": "Kubernetes", "jobs": 1}, {"skill": "RAG", "jobs": 1}]


def test_generation_is_an_audited_run(
    client: TestClient,
    auth_headers: dict[str, str],
    groq: FakeProvider,
    gaps: list[str],
    db_session: Session,
) -> None:
    groq.script = [REPLY]
    roadmap = _generate(client, auth_headers).json()["data"]

    run = client.get(f"{RUNS}/{roadmap['agent_run_id']}", headers=auth_headers).json()["data"]

    assert (run["agent_name"], run["workflow_name"], run["status"]) == (
        "learning",
        "roadmap",
        "completed",
    )
    assert run["prompt_version"] == "learning_roadmap/v1"
    assert [log["event_type"] for log in run["audit_logs"]] == ["step.plan", "run.completed"]
    event = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "learning.roadmap_generated")
    ).one()
    assert event.event_metadata == {"run_id": run["id"], "items": 2, "gaps": 3}


def test_an_invented_skill_is_retried(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, gaps: list[str]
) -> None:
    invented = json.dumps({"items": [{**ITEMS[0], "skill": "Rust"}]})
    groq.script = [invented, REPLY]

    roadmap = _generate(client, auth_headers).json()["data"]

    assert [item["skill"] for item in roadmap["items"]] == ["Kubernetes", "RAG"]


def test_a_failure_keeps_the_current_roadmap(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, gaps: list[str]
) -> None:
    groq.script = [REPLY]
    first = _generate(client, auth_headers).json()["data"]
    groq.script = [ProviderError("quota", "limit")]

    failed = _generate(client, auth_headers)

    assert failed.status_code == 503
    assert failed.json()["error"]["details"][-1]["field"] == "run_id"
    assert client.get(ROADMAP, headers=auth_headers).json()["data"]["id"] == first["id"]


def test_adopting_an_item_creates_a_planned_activity_once(
    client: TestClient,
    auth_headers: dict[str, str],
    groq: FakeProvider,
    gaps: list[str],
    db_session: Session,
) -> None:
    groq.script = [REPLY]
    roadmap = _generate(client, auth_headers).json()["data"]

    adopted = _adopt(client, auth_headers, roadmap["id"], 2)
    again = _adopt(client, auth_headers, roadmap["id"], 2)

    assert adopted.status_code == 201, adopted.text
    data = adopted.json()["data"]
    activity = data["activity"]
    assert (activity["activity"], activity["status"], activity["skill"]) == (
        ITEMS[1]["activity"],
        "planned",
        None,
    )
    assert data["roadmap"]["items"][1]["adopted_activity_id"] == activity["id"]
    stored = client.get(ROADMAP, headers=auth_headers).json()["data"]
    assert stored["items"][1]["adopted_activity_id"] == activity["id"]
    assert again.status_code == 409
    assert again.json()["error"]["details"][0]["message"] == activity["id"]
    types = {e.event_type for e in db_session.scalars(select(AuditEvent))}
    assert {"learning.activity_added", "learning.roadmap_item_adopted"} <= types


def test_adopting_links_a_skill_the_user_added_since(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, gaps: list[str]
) -> None:
    groq.script = [REPLY]
    roadmap = _generate(client, auth_headers).json()["data"]
    skill = client.post("/api/v1/skills", headers=auth_headers, json={"name": "Kubernetes"})

    activity = _adopt(client, auth_headers, roadmap["id"], 1).json()["data"]["activity"]

    assert activity["skill"]["id"] == skill.json()["data"]["id"]


def test_adopt_rules(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, gaps: list[str]
) -> None:
    groq.script = [REPLY, REPLY]
    old = _generate(client, auth_headers).json()["data"]
    _generate(client, auth_headers)

    assert _adopt(client, auth_headers, old["id"], 1).status_code == 409  # replaced
    current = client.get(ROADMAP, headers=auth_headers).json()["data"]
    assert _adopt(client, auth_headers, current["id"], 3).status_code == 404
    assert _adopt(client, auth_headers, current["id"], 0).status_code == 422
    assert _adopt(client, auth_headers, "missing", 1).status_code == 404
