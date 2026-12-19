import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.resume_skill_extractor import ResumeSkillsOutput
from app.integrations.llm.errors import ProviderError
from app.models.audit import AuditEvent
from app.services import llm_service
from app.services.resume_import_service import MAX_ANALYSED_CHARS
from tests.fakes import FakeProvider

URL = "/api/v1/career-profile/resume/extract-skills"
MARKDOWN = (
    "# Jane Doe\njane@example.com\n## Skills\nPython, Kubernetes\n"
    "Built ETL pipelines in Python at Acme (2021-2024)."
)
EXCERPT = "Built ETL pipelines in Python at Acme (2021-2024)."
REPLY = json.dumps(
    {
        "skills": [
            {
                "name": "Python",
                "category": "Backend",
                "proficiency": "advanced",
                "evidence_excerpt": EXCERPT,
            },
            {"name": "Kubernetes", "category": None, "proficiency": None, "evidence_excerpt": None},
        ]
    }
)


@pytest.fixture(autouse=True)
def no_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_service, "RETRY_DELAY_SECONDS", 0)


@pytest.fixture
def groq(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["groq"]


def _extract(client: TestClient, headers: dict[str, str], markdown: str = MARKDOWN) -> Any:
    return client.post(URL, headers=headers, json={"filename": "cv.pdf", "markdown": markdown})


def test_extraction_needs_authentication(client: TestClient) -> None:
    assert client.post(URL, json={"markdown": MARKDOWN}).status_code == 401


@pytest.mark.parametrize(
    "body", [{}, {"markdown": ""}, {"markdown": "x" * 100_001}, {"markdown": "x", "extra": 1}]
)
def test_invalid_bodies_never_reach_the_provider(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, body: dict[str, Any]
) -> None:
    assert client.post(URL, headers=auth_headers, json=body).status_code == 422
    assert groq.requests == []


def test_skills_are_proposed_not_saved(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [REPLY]

    response = _extract(client, auth_headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["truncated"] is False
    assert data["skills"][0] == {
        "name": "Python",
        "category": "Backend",
        "proficiency": "advanced",
        "evidence_excerpt": EXCERPT,
    }
    assert client.get("/api/v1/skills", headers=auth_headers).json()["data"] == []


def test_contact_details_are_masked_before_the_provider(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [REPLY]

    _extract(client, auth_headers)

    assert "jane@example.com" not in groq.requests[0].user
    assert "[email]" in groq.requests[0].user


def test_an_invented_skill_is_retried_then_accepted(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    invented = json.dumps(
        {
            "skills": [
                {"name": "Rust", "category": None, "proficiency": None, "evidence_excerpt": None}
            ]
        }
    )
    groq.script = [invented, REPLY]

    response = _extract(client, auth_headers)

    assert [s["name"] for s in response.json()["data"]["skills"]] == ["Python", "Kubernetes"]
    assert len(groq.requests) == 2


def test_only_the_start_of_a_long_resume_is_analysed(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [json.dumps({"skills": []})]
    long_resume = "Python " + "x" * MAX_ANALYSED_CHARS + " TAIL_MARKER"

    response = _extract(client, auth_headers, long_resume)

    assert response.json()["data"] == {"skills": [], "truncated": True}
    assert "TAIL_MARKER" not in groq.requests[0].user


def test_embedded_images_do_not_use_the_analysis_budget(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [REPLY]
    image = "![](data:image/png;base64," + "A+/" * MAX_ANALYSED_CHARS + ")"

    response = _extract(client, auth_headers, image + "\n" + MARKDOWN)

    assert response.json()["data"]["truncated"] is False
    assert "base64" not in groq.requests[0].user
    assert "Kubernetes" in groq.requests[0].user


def test_the_llm_schema_requires_every_property() -> None:
    # Groq's strict structured output rejects a schema with optional properties (HTTP 400).
    schema = ResumeSkillsOutput.model_json_schema()
    skill = schema["$defs"]["ProposedSkill"]

    assert set(skill["required"]) == set(skill["properties"])


def test_a_provider_failure_is_a_503(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [ProviderError("quota", "limit")]

    response = _extract(client, auth_headers)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "PROVIDER_QUOTA_EXCEEDED"


def test_the_audit_holds_counts_only(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, db_session: Session
) -> None:
    groq.script = [REPLY]

    _extract(client, auth_headers)

    event = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "resume.skills_extracted")
    ).one()
    assert event.event_metadata == {"skill_count": 2, "truncated": False, "provider": "groq"}
    assert "Python" not in f"{event.summary} {event.event_metadata}"
