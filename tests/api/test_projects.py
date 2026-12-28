import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.llm.errors import ProviderError
from app.models.audit import AuditEvent
from tests.fakes import FakeProvider

PROJECTS = "/api/v1/projects"
QUESTIONS = "/api/v1/questions"
EXTRACT = "/api/v1/career-profile/resume/extract-projects"
MARKDOWN = (
    "# Jane Doe\njane@example.com\n## Projects\n**Ledger** (2023) - Backend lead\n"
    "- Built a double-entry ledger with FastAPI and Postgres.\n"
    "- Cut reconciliation time by 40%."
)
PROPOSAL = {
    "name": "Ledger",
    "role": "Backend lead",
    "period": "2023",
    "tech_stack": ["FastAPI", "Postgres"],
    "highlights": [
        "Built a double-entry ledger with FastAPI and Postgres.",
        "Cut reconciliation time by 40%.",
    ],
}


@pytest.fixture
def groq(app: FastAPI) -> FakeProvider:
    return app.state.llm_providers["groq"]


def _create(client: TestClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    body = {
        "name": "Ledger",
        "description": "A double-entry ledger.",
        "tech_stack": ["FastAPI"],
    } | body
    response = client.post(PROJECTS, headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _questions(*items: tuple[str, str | None]) -> str:
    return json.dumps(
        {
            "questions": [
                {"question": q, "kind": "technical", "technology": tech, "hint": "Be specific."}
                for q, tech in items
            ]
        }
    )


GENERATED = _questions(
    ("Why FastAPI for the ledger?", "fastapi"),
    ("How do you keep entries balanced?", None),
    ("What would you change now?", None),
)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", PROJECTS),
        ("post", PROJECTS),
        ("get", f"{PROJECTS}/x"),
        ("patch", f"{PROJECTS}/x"),
        ("delete", f"{PROJECTS}/x"),
        ("post", f"{PROJECTS}/x/questions/generate"),
        ("post", EXTRACT),
    ],
)
def test_project_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code == 401


def test_create_list_update_delete(client: TestClient, auth_headers: dict[str, str]) -> None:
    project = _create(client, auth_headers, role="Lead", period="2023")
    url = f"{PROJECTS}/{project['id']}"

    listed = client.get(PROJECTS, headers=auth_headers, params={"q": "ledg"}).json()
    assert [p["id"] for p in listed["data"]] == [project["id"]]
    assert listed["meta"]["total"] == 1
    updated = client.patch(url, headers=auth_headers, json={"role": None, "name": "LEDGER"})
    assert (updated.json()["data"]["name"], updated.json()["data"]["role"]) == ("LEDGER", None)
    assert client.patch(url, headers=auth_headers, json={"name": None}).status_code == 422
    assert client.patch(url, headers=auth_headers, json={"tech_stack": None}).status_code == 422
    assert client.delete(url, headers=auth_headers).status_code == 200
    assert client.get(url, headers=auth_headers).status_code == 404


def test_a_project_name_is_unique(client: TestClient, auth_headers: dict[str, str]) -> None:
    _create(client, auth_headers)
    other = _create(client, auth_headers, name="Other")

    again = client.post(PROJECTS, headers=auth_headers, json={"name": "  ledger "})
    renamed = client.patch(
        f"{PROJECTS}/{other['id']}", headers=auth_headers, json={"name": "Ledger"}
    )

    assert (again.status_code, renamed.status_code) == (409, 409)


def test_questions_belong_to_a_project_and_outlive_it(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    project_id = _create(client, auth_headers)["id"]
    body = {"question": "Why a ledger?", "project_id": project_id}
    question = client.post(QUESTIONS, headers=auth_headers, json=body).json()["data"]
    client.post(QUESTIONS, headers=auth_headers, json={"question": "Unrelated"})

    listed = client.get(QUESTIONS, headers=auth_headers, params={"project_id": project_id})
    assert [q["id"] for q in listed.json()["data"]] == [question["id"]]
    missing = {"question": "?", "project_id": "x"}
    assert client.post(QUESTIONS, headers=auth_headers, json=missing).status_code == 404

    client.delete(f"{PROJECTS}/{project_id}", headers=auth_headers)

    stored = client.get(f"{QUESTIONS}/{question['id']}", headers=auth_headers).json()["data"]
    assert stored["project_id"] is None


def test_generated_questions_are_proposed_not_saved(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    project_id = _create(client, auth_headers, url="https://example.com/ledger")["id"]
    groq.script = [GENERATED]

    response = client.post(f"{PROJECTS}/{project_id}/questions/generate", headers=auth_headers)

    assert response.status_code == 200, response.text
    proposals = response.json()["data"]["questions"]
    assert proposals[0]["technology"] == "FastAPI"
    assert len(proposals) == 3
    assert "double-entry" in groq.requests[0].user
    assert "example.com" not in groq.requests[0].user
    assert client.get(QUESTIONS, headers=auth_headers).json()["data"] == []


def test_saved_questions_are_not_proposed_again(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    project_id = _create(client, auth_headers)["id"]
    body = {"question": "why fastapi  for the ledger?", "project_id": project_id}
    client.post(QUESTIONS, headers=auth_headers, json=body)
    groq.script = [GENERATED]

    response = client.post(f"{PROJECTS}/{project_id}/questions/generate", headers=auth_headers)

    assert len(response.json()["data"]["questions"]) == 2
    assert "why fastapi" in groq.requests[0].user


def test_a_question_about_an_unlisted_technology_is_retried(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    project_id = _create(client, auth_headers)["id"]
    invented = _questions(("Why Kafka?", "Kafka"), ("Two?", None), ("Three?", None))
    groq.script = [invented, GENERATED]

    response = client.post(f"{PROJECTS}/{project_id}/questions/generate", headers=auth_headers)

    assert response.status_code == 200, response.text
    assert len(groq.requests) == 2


def test_generating_needs_something_to_ask_about(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    project_id = _create(client, auth_headers, description=None, tech_stack=[])["id"]

    response = client.post(f"{PROJECTS}/{project_id}/questions/generate", headers=auth_headers)

    assert response.status_code == 409
    assert groq.requests == []


def test_resume_projects_are_proposed_not_saved(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [json.dumps({"projects": [PROPOSAL]})]

    response = client.post(EXTRACT, headers=auth_headers, json={"markdown": MARKDOWN})

    assert response.status_code == 200, response.text
    project = response.json()["data"]["projects"][0]
    assert project["description"] == "\n".join(PROPOSAL["highlights"])
    assert project["tech_stack"] == ["FastAPI", "Postgres"]
    assert "jane@example.com" not in groq.requests[0].user
    assert client.get(PROJECTS, headers=auth_headers).json()["data"] == []
    # The proposal posts to POST /projects unchanged.
    assert client.post(PROJECTS, headers=auth_headers, json=project).status_code == 201


@pytest.mark.parametrize(
    ("invented", "expected"),
    [
        ({"role": "CTO"}, {"role": None}),
        ({"period": "1999"}, {"period": None}),
        ({"tech_stack": ["FastAPI", "Kafka", "Postgres"]}, {}),
        ({"highlights": [*PROPOSAL["highlights"], "Led a team of ten."]}, {}),
    ],
)
def test_an_unsupported_claim_is_dropped_and_the_rest_is_kept(
    client: TestClient,
    auth_headers: dict[str, str],
    groq: FakeProvider,
    invented: dict[str, Any],
    expected: dict[str, Any],
) -> None:
    groq.script = [json.dumps({"projects": [PROPOSAL | invented]})]

    response = client.post(EXTRACT, headers=auth_headers, json={"markdown": MARKDOWN})

    assert response.status_code == 200, response.text
    assert len(groq.requests) == 1
    (project,) = response.json()["data"]["projects"]
    assert (
        project
        == {
            "name": "Ledger",
            "role": "Backend lead",
            "period": "2023",
            "tech_stack": ["FastAPI", "Postgres"],
            "description": "\n".join(PROPOSAL["highlights"]),
            "url": None,
        }
        | expected
    )


def test_a_project_whose_name_is_not_in_the_resume_is_dropped(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    groq.script = [json.dumps({"projects": [PROPOSAL | {"name": "Rocket"}, PROPOSAL]})]

    response = client.post(EXTRACT, headers=auth_headers, json={"markdown": MARKDOWN})

    assert response.status_code == 200, response.text
    assert [p["name"] for p in response.json()["data"]["projects"]] == ["Ledger"]


def test_a_provider_quota_is_a_503(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider
) -> None:
    project_id = _create(client, auth_headers)["id"]
    groq.script = [ProviderError("quota", "limit")]

    response = client.post(f"{PROJECTS}/{project_id}/questions/generate", headers=auth_headers)

    assert response.status_code == 503


def test_audit_events_never_hold_the_text(
    client: TestClient, auth_headers: dict[str, str], groq: FakeProvider, db_session: Session
) -> None:
    project_id = _create(client, auth_headers)["id"]
    groq.script = [GENERATED, json.dumps({"projects": [PROPOSAL]})]
    client.post(f"{PROJECTS}/{project_id}/questions/generate", headers=auth_headers)
    client.post(EXTRACT, headers=auth_headers, json={"markdown": MARKDOWN})

    events = db_session.scalars(select(AuditEvent)).all()

    types = {e.event_type for e in events}
    assert {"project.added", "project.questions_proposed", "resume.projects_extracted"} <= types
    recorded = " ".join(f"{e.summary} {e.event_metadata}" for e in events)
    assert "Ledger" not in recorded and "FastAPI" not in recorded
