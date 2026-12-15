import json
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.github.client import GitHubError, GitHubLink
from app.models.audit import AuditEvent
from app.models.profile_optimizer import ProfileApproval, ProfileRecommendation
from app.models.sync import SyncEvent
from app.services.sync_records import DECISIONS_PATH, PROFILE_PATH, QUEUE_PATH, SKILLS_PATH
from tests.api.test_profile_optimizer import _setup
from tests.fakes import FakeGitHub

BASE = "/api/v1/sync"
PROFILE = {
    "target_roles": ["AI Engineer"],
    "experience_years": 4,
    "current_salary": 2400000,
    "expected_salary": 3600000,
    "career_goals": "Lead GenAI work; reach me at me@example.com or 9876543210",
}


@pytest.fixture
def github(app: FastAPI) -> FakeGitHub:
    fake = FakeGitHub()
    app.state.github = GitHubLink(fake, "owner/career-sync", "main")
    return fake


def _post(client: TestClient, headers: dict[str, str], path: str, **body: Any) -> Any:
    return client.post(BASE + path, headers=headers, json=body or None)


def _push(client: TestClient, headers: dict[str, str]) -> dict[str, int]:
    response = _post(client, headers, "/github/push")
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _document(github: FakeGitHub, path: str) -> Any:
    return json.loads(github.files[path].content)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/github/push"),
        ("post", "/github/pull"),
        ("get", "/status"),
        ("get", "/queue"),
        ("post", "/resolve-conflict"),
    ],
)
def test_endpoints_need_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, BASE + path).status_code == 401


def test_not_configured(client: TestClient, auth_headers: dict[str, str]) -> None:
    status = client.get(f"{BASE}/status", headers=auth_headers).json()["data"]

    assert status["configured"] is False and status["repo"] is None
    for path in ("/github/push", "/github/pull"):
        response = _post(client, auth_headers, path)
        assert response.status_code == 409
        assert "GITHUB_SYNC_REPO" in response.json()["error"]["message"]


def test_push_writes_sanitized_records_only(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub
) -> None:
    created = _setup(client, auth_headers)
    put = client.put("/api/v1/career-profile", headers=auth_headers, json=PROFILE)
    assert put.status_code == 200, put.text
    client.post(
        f"/api/v1/profile-optimizer/recommendations/{created['headline']['id']}/approve",
        headers=auth_headers,
    )

    result = _push(client, auth_headers)

    assert result == {"pushed": 3, "unchanged": 0, "conflicts": 0, "failed": 0}
    everything = b"".join(file.content for file in github.files.values()).decode()
    for private in ("2400000", "3600000", "me@example.com", "9876543210", "rag-service"):
        assert private not in everything  # salaries, contacts, evidence references
    profile = _document(github, PROFILE_PATH)["profile"]
    assert profile["career_goals"] == "Lead GenAI work; reach me at [email] or [phone]"
    skills = {s["name"]: s for s in _document(github, SKILLS_PATH)["skills"]}
    assert skills["Python"]["verification_status"] == "verified"
    assert set(skills["Python"]) == {"name", "category", "proficiency", "verification_status"}
    [update] = _document(github, QUEUE_PATH)["updates"]
    assert update["section"] == "headline" and update["status"] == "queued"


def test_unchanged_records_are_not_pushed_again(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub
) -> None:
    _push(client, auth_headers)
    again = _push(client, auth_headers)
    client.post("/api/v1/skills", headers=auth_headers, json={"name": "Rust"})
    changed = _push(client, auth_headers)

    assert again == {"pushed": 0, "unchanged": 3, "conflicts": 0, "failed": 0}
    assert changed["pushed"] == 1
    assert github.writes == [PROFILE_PATH, SKILLS_PATH, QUEUE_PATH, SKILLS_PATH]


def test_a_file_changed_on_github_is_a_conflict(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub, db_session: Session
) -> None:
    _push(client, auth_headers)
    remote_sha = github.write(SKILLS_PATH, b'{"edited": "on GitHub"}')
    client.post("/api/v1/skills", headers=auth_headers, json={"name": "Rust"})

    result = _push(client, auth_headers)
    queue = client.get(f"{BASE}/queue", headers=auth_headers).json()

    assert result["conflicts"] == 1 and result["pushed"] == 0
    assert github.files[SKILLS_PATH].content == b'{"edited": "on GitHub"}'  # not overwritten
    [event] = queue["data"]
    assert event["sync_status"] == "conflict"
    assert event["conflict_data"] == {"path": SKILLS_PATH, "remote_sha": remote_sha}
    assert queue["meta"]["total"] == 1
    assert _push(client, auth_headers)["conflicts"] == 1  # waits for a resolution


def test_a_file_this_app_never_wrote_is_not_overwritten(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub
) -> None:
    github.write(PROFILE_PATH, b"someone else's file")

    assert _push(client, auth_headers)["conflicts"] == 1


def test_keep_local_overwrites_the_remote_file(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub
) -> None:
    _push(client, auth_headers)
    github.write(SKILLS_PATH, b"remote edit")
    client.post("/api/v1/skills", headers=auth_headers, json={"name": "Rust"})
    _push(client, auth_headers)
    event = client.get(f"{BASE}/queue", headers=auth_headers).json()["data"][0]

    response = _post(
        client, auth_headers, "/resolve-conflict", event_id=event["id"], resolution="keep_local"
    )

    assert response.status_code == 200, response.text
    resolved = response.json()["data"]
    assert resolved["sync_status"] == "synced"
    assert resolved["conflict_data"]["resolution"] == "keep_local"
    assert "Rust" in github.files[SKILLS_PATH].content.decode()
    assert _push(client, auth_headers) == {"pushed": 0, "unchanged": 3, "conflicts": 0, "failed": 0}
    again = _post(
        client, auth_headers, "/resolve-conflict", event_id=event["id"], resolution="keep_local"
    )
    assert again.status_code == 409


def test_keep_remote_keeps_github_until_the_next_local_change(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub
) -> None:
    _push(client, auth_headers)
    github.write(SKILLS_PATH, b"remote edit")
    client.post("/api/v1/skills", headers=auth_headers, json={"name": "Rust"})
    _push(client, auth_headers)
    event = client.get(f"{BASE}/queue", headers=auth_headers).json()["data"][0]

    _post(client, auth_headers, "/resolve-conflict", event_id=event["id"], resolution="keep_remote")
    unchanged = _push(client, auth_headers)
    client.post("/api/v1/skills", headers=auth_headers, json={"name": "Go"})
    later = _push(client, auth_headers)

    assert github.files[SKILLS_PATH].content != b"remote edit"
    assert later["pushed"] == 1
    assert unchanged["conflicts"] == 0


def test_resolve_conflict_errors(client: TestClient, auth_headers: dict[str, str]) -> None:
    missing = _post(
        client, auth_headers, "/resolve-conflict", event_id="x", resolution="keep_local"
    )
    invalid = _post(client, auth_headers, "/resolve-conflict", event_id="x", resolution="merge")

    assert missing.status_code == 404
    assert invalid.status_code == 422


def test_failures_are_recorded_and_retried(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub
) -> None:
    github.fail = GitHubError("unauthorized", "bad token")

    response = _post(client, auth_headers, "/github/push")
    failed = client.get(f"{BASE}/queue", headers=auth_headers).json()["data"]
    github.fail = None
    retry = _push(client, auth_headers)

    assert response.status_code == 502
    assert response.json()["error"]["details"] == [{"field": "github", "message": "unauthorized"}]
    assert {e["sync_status"] for e in failed} == {"failed"}
    assert retry["pushed"] == 3
    assert client.get(f"{BASE}/queue", headers=auth_headers).json()["data"] == []


def test_pull_applies_each_decision_once(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub, db_session: Session
) -> None:
    created = _setup(client, auth_headers)
    headline, skills = created["headline"]["id"], created["key_skills"]["id"]
    decisions = [
        {"recommendation_id": headline, "decision": "approved"},
        {"recommendation_id": skills, "decision": "rejected"},
        {"recommendation_id": "unknown-id", "decision": "approved"},
    ]
    github.write(DECISIONS_PATH, json.dumps({"decisions": decisions}).encode())

    first = _post(client, auth_headers, "/github/pull").json()["data"]
    second = _post(client, auth_headers, "/github/pull").json()["data"]

    assert first == {"applied": 2, "skipped": 0, "failed": 1}
    assert second == {"applied": 0, "skipped": 3, "failed": 0}
    approvals = db_session.scalars(select(ProfileApproval)).all()
    assert {(a.recommendation_id, a.decision, a.decided_by) for a in approvals} == {
        (headline, "approved", "github"),
        (skills, "rejected", "github"),
    }
    [failed] = client.get(f"{BASE}/queue", headers=auth_headers).json()["data"]
    assert (failed["entity_id"], failed["conflict_data"]) == ("unknown-id", {"error": "NOT_FOUND"})


def test_a_decision_that_no_longer_applies_fails(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub, db_session: Session
) -> None:
    headline = _setup(client, auth_headers)["headline"]["id"]
    client.post(
        f"/api/v1/profile-optimizer/recommendations/{headline}/reject", headers=auth_headers
    )
    body = {"decisions": [{"recommendation_id": headline, "decision": "approved"}]}
    github.write(DECISIONS_PATH, json.dumps(body).encode())

    result = _post(client, auth_headers, "/github/pull").json()["data"]

    assert result == {"applied": 0, "skipped": 0, "failed": 1}
    assert db_session.get(ProfileRecommendation, headline).status == "rejected"
    event = db_session.scalars(select(SyncEvent)).one()
    assert event.conflict_data == {"error": "CONFLICT"}


@pytest.mark.parametrize(
    "content",
    [b"not json", b'{"decisions": [{"recommendation_id": "x", "decision": "maybe"}]}', b"[]"],
)
def test_a_malformed_inbox_applies_nothing(
    client: TestClient,
    auth_headers: dict[str, str],
    github: FakeGitHub,
    db_session: Session,
    content: bytes,
) -> None:
    github.write(DECISIONS_PATH, content)

    response = _post(client, auth_headers, "/github/pull")

    assert response.status_code == 502
    assert response.json()["error"]["details"] == [{"field": "github", "message": "malformed"}]
    assert db_session.scalars(select(SyncEvent)).all() == []


def test_no_inbox_is_nothing_to_pull(
    client: TestClient, auth_headers: dict[str, str], github: FakeGitHub, db_session: Session
) -> None:
    result = _post(client, auth_headers, "/github/pull").json()["data"]

    assert result == {"applied": 0, "skipped": 0, "failed": 0}
    status = client.get(f"{BASE}/status", headers=auth_headers).json()["data"]
    assert status["configured"] is True and status["repo"] == "owner/career-sync"
    assert status["last_pull_at"] is not None
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "sync.pulled")
    ).one()
    assert audit.event_metadata == {"applied": 0, "skipped": 0, "failed": 0}
