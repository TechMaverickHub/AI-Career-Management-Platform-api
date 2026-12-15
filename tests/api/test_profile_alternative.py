import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.integrations.llm.errors import ProviderError
from app.services import llm_service
from tests.api.test_profile_optimizer import RECOMMENDATIONS, _decide, _setup
from tests.fakes import FakeProvider

RUNS = "/api/v1/assistant/runs"
HEADLINE = json.dumps(
    {
        "content": "AI Engineer with 4 years shipping LangGraph and Python services",
        "reason": "Reads as a sentence and leads with delivery.",
        "skills_used": ["LangGraph", "Python"],
    }
)


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "RETRY_DELAY_SECONDS", 0)


@pytest.fixture
def groq(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["groq"]


def _alternative(client: TestClient, headers: dict[str, str], rec_id: str) -> Any:
    return client.post(f"{RECOMMENDATIONS}/{rec_id}/alternative", headers=headers)


def test_alternative_needs_authentication(client: TestClient) -> None:
    assert client.post(f"{RECOMMENDATIONS}/x/alternative").status_code == 401


def test_an_alternative_headline_replaces_the_pending_one(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    original = _setup(client, auth_headers)["headline"]
    groq.script = [HEADLINE]

    response = _alternative(client, auth_headers, original["id"])

    assert response.status_code == 201, response.text
    created = response.json()["data"]
    assert created["status"] == "pending"
    assert created["suggested_content"].startswith("AI Engineer with 4 years")
    assert created["prompt_version"] == "profile_alternative/v1"
    assert created["confidence"] == original["confidence"]
    link = created["supporting_evidence"][-1]
    assert link["alternative_to"] == original["id"]
    old = client.get(f"{RECOMMENDATIONS}/{original['id']}", headers=auth_headers).json()["data"]
    assert old["status"] == "superseded"
    facts = groq.requests[0].user
    assert '"experience_years": "4"' in facts
    assert '{"name": "Docker", "verified": false' in facts
    run = client.get(f"{RUNS}/{link['run_id']}", headers=auth_headers).json()["data"]
    assert (run["agent_name"], run["workflow_name"], run["status"]) == (
        "profile",
        "alternative",
        "completed",
    )
    assert [log["event_type"] for log in run["audit_logs"]] == [
        "step.write_alternative",
        "run.completed",
    ]


def test_an_alternative_can_be_approved_like_any_suggestion(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    original = _setup(client, auth_headers)["key_skills"]
    groq.script = [
        json.dumps({"content": "langgraph, python", "reason": "Shorter.", "skills_used": []})
    ]
    created = _alternative(client, auth_headers, original["id"]).json()["data"]

    approved = _decide(client, auth_headers, created["id"], "approve").json()["data"]

    assert created["suggested_content"] == "LangGraph, Python"
    assert approved["status"] == "approved"
    assert approved["update"]["status"] == "queued"


def test_a_headline_naming_an_unverified_skill_is_retried(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    original = _setup(client, auth_headers)["headline"]
    unverified = json.dumps(
        {"content": "Docker engineer", "reason": "Different.", "skills_used": ["Docker"]}
    )
    groq.script = [unverified, HEADLINE]

    assert _alternative(client, auth_headers, original["id"]).status_code == 201
    assert len(groq.requests) == 2


def test_alternative_rules(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    original = _setup(client, auth_headers)["headline"]
    _decide(client, auth_headers, original["id"], "reject")

    assert _alternative(client, auth_headers, original["id"]).status_code == 409  # not pending
    assert _alternative(client, auth_headers, "missing").status_code == 404
    skills = client.get("/api/v1/skills", headers=auth_headers).json()["data"]
    python = next(s for s in skills if s["name"] == "Python")
    blocked = client.patch(
        f"/api/v1/skills/{python['id']}", headers=auth_headers, json={"name": "Py"}
    )
    draft_id = blocked.json()["error"]["details"][1]["message"]  # a pending verified_skill draft
    structured = _alternative(client, auth_headers, draft_id)
    assert structured.status_code == 409
    assert structured.json()["error"]["details"][0]["message"] == "verified_skill"
    assert groq.requests == []


def test_a_failure_leaves_the_suggestion_pending(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    original = _setup(client, auth_headers)["headline"]
    groq.script = [ProviderError("quota", "limit")]

    failed = _alternative(client, auth_headers, original["id"])

    assert failed.status_code == 503
    assert failed.json()["error"]["details"][-1]["field"] == "run_id"
    still = client.get(f"{RECOMMENDATIONS}/{original['id']}", headers=auth_headers).json()["data"]
    assert still["status"] == "pending"
