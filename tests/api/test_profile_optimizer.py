from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.base import utc_now
from app.models.profile_optimizer import ProfileRecommendation, ProfileUpdateQueueItem
from app.models.skill import Skill

BASE = "/api/v1/profile-optimizer"
RECOMMENDATIONS = f"{BASE}/recommendations"
PROFILE = "/api/v1/career-profile"
SKILLS = "/api/v1/skills"
JOBS = "/api/v1/jobs"
EVIDENCE = {
    "source_type": "project",
    "source_reference": "https://github.com/example/rag-service",
    "evidence_description": "Built and deployed a RAG service.",
}
JOB_BODY: dict[str, Any] = {
    "title": "AI Engineer",
    "company_name": "Acme",
    "description": "Build RAG services in Python with LangGraph and Docker.",
}


def _skill(client: TestClient, headers: dict[str, str], name: str, verified: bool = False) -> str:
    response = client.post(SKILLS, headers=headers, json={"name": name})
    assert response.status_code == 201, response.text
    skill_id = response.json()["data"]["id"]
    if verified:
        verify = client.post(f"{SKILLS}/{skill_id}/verify", headers=headers, json=EVIDENCE)
        assert verify.status_code == 201, verify.text
    return skill_id


def _evaluate(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    response = client.post(f"{BASE}/evaluate", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _setup(client: TestClient, headers: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Profile, skills and one scored job; returns the evaluation's recommendations by section."""
    profile = {"target_roles": ["AI Engineer"], "experience_years": 4}
    assert client.put(PROFILE, headers=headers, json=profile).status_code == 200
    _skill(client, headers, "Docker")
    _skill(client, headers, "Python", verified=True)
    _skill(client, headers, "LangGraph", verified=True)
    _skill(client, headers, "Airflow")
    job = client.post(f"{JOBS}/import", headers=headers, json=JOB_BODY).json()["data"]
    assert client.post(f"{JOBS}/{job['id']}/evaluate", headers=headers).status_code == 201
    return {r["section"]: r for r in _evaluate(client, headers)["created"]}


def _decide(
    client: TestClient, headers: dict[str, str], rec_id: str, action: str, **body: Any
) -> Any:
    return client.post(f"{RECOMMENDATIONS}/{rec_id}/{action}", headers=headers, json=body or None)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", f"{BASE}/evaluate"),
        ("get", RECOMMENDATIONS),
        ("get", f"{RECOMMENDATIONS}/x"),
        ("post", f"{RECOMMENDATIONS}/x/approve"),
        ("post", f"{RECOMMENDATIONS}/x/reject"),
        ("post", f"{RECOMMENDATIONS}/x/edit"),
    ],
)
def test_endpoints_need_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def test_evaluate_builds_evidence_only_suggestions(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    created = _setup(client, auth_headers)

    skills, headline = created["key_skills"], created["headline"]
    # Verified first, then by demand (the scored job matched Python, LangGraph, Docker).
    assert skills["suggested_content"] == "LangGraph, Python, Docker, Airflow"
    assert skills["confidence"] == 50
    assert skills["original_content"] is None
    assert skills["prompt_version"] == "rules-1.0"
    assert {"skill": "Docker", "verified": False, "demand": 1} in skills["supporting_evidence"]
    assert headline["suggested_content"] == "AI Engineer | 4 years | LangGraph, Python"
    assert headline["confidence"] == 100
    assert headline["status"] == "pending"


def test_evaluate_flags_missing_fields_and_needs_data(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    result = _evaluate(client, auth_headers)

    assert result["created"] == []
    assert "target_roles" in result["missing_profile_fields"]
    assert "experience_years" in result["missing_profile_fields"]


def test_re_evaluating_keeps_identical_and_supersedes_changed(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    first = _setup(client, auth_headers)

    again = _evaluate(client, auth_headers)
    assert (again["created"], again["unchanged"], again["superseded"]) == ([], 2, 0)

    _skill(client, auth_headers, "Kubernetes")
    changed = _evaluate(client, auth_headers)

    assert [r["section"] for r in changed["created"]] == ["key_skills"]
    assert changed["superseded"] == 1
    old = client.get(f"{RECOMMENDATIONS}/{first['key_skills']['id']}", headers=auth_headers)
    assert old.json()["data"]["status"] == "superseded"


def test_approve_queues_one_update_per_day(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    created = _setup(client, auth_headers)

    first = _decide(client, auth_headers, created["key_skills"]["id"], "approve")
    second = _decide(client, auth_headers, created["headline"]["id"], "approve")

    assert first.status_code == 200, first.text
    assert first.json()["data"]["status"] == "approved"
    assert first.json()["data"]["update"]["status"] == "queued"
    assert first.json()["data"]["decisions"][0]["decision"] == "approved"
    # The second approval today waits as "approved" instead of being queued.
    assert second.json()["data"]["update"]["status"] == "approved"
    assert second.json()["data"]["update"]["queued_at"] is None
    items = db_session.scalars(select(ProfileUpdateQueueItem)).all()
    assert sorted(i.idempotency_key for i in items) == sorted(
        f"profile_update:{created[s]['id']}" for s in ("key_skills", "headline")
    )


def test_an_approved_suggestion_is_not_proposed_again(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    created = _setup(client, auth_headers)
    _decide(client, auth_headers, created["key_skills"]["id"], "approve")

    again = _evaluate(client, auth_headers)
    assert again["created"] == []

    _skill(client, auth_headers, "Kubernetes")
    changed = _evaluate(client, auth_headers)["created"][0]
    # The last approved content is the baseline of the next suggestion.
    assert changed["original_content"] == created["key_skills"]["suggested_content"]


def test_decisions_need_a_pending_recommendation(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    rec_id = _setup(client, auth_headers)["headline"]["id"]
    assert _decide(client, auth_headers, rec_id, "reject").status_code == 200

    for action, body in (("approve", {}), ("reject", {}), ("edit", {"suggested_content": "x"})):
        response = _decide(client, auth_headers, rec_id, action, **body)
        assert response.status_code == 409, action
        assert response.json()["error"]["details"][0]["message"] == "rejected"
    missing = _decide(client, auth_headers, "missing", "approve")
    assert missing.status_code == 404


def test_edit_keeps_it_pending_until_approved(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    rec_id = _setup(client, auth_headers)["headline"]["id"]

    edited = _decide(client, auth_headers, rec_id, "edit", suggested_content=" AI Engineer ")
    approved = _decide(client, auth_headers, rec_id, "approve")

    assert edited.status_code == 200, edited.text
    assert edited.json()["data"]["status"] == "pending"
    assert edited.json()["data"]["suggested_content"] == "AI Engineer"
    data = approved.json()["data"]
    assert [d["decision"] for d in data["decisions"]] == ["edited", "approved"]
    assert data["decisions"][0]["edited_content"] == "AI Engineer"
    item = db_session.scalars(select(ProfileUpdateQueueItem)).one()
    assert item.approved_content == "AI Engineer"


def test_edit_validates_the_content(client: TestClient, auth_headers: dict[str, str]) -> None:
    rec_id = _setup(client, auth_headers)["headline"]["id"]

    too_long = _decide(client, auth_headers, rec_id, "edit", suggested_content="x" * 251)
    empty = _decide(client, auth_headers, rec_id, "edit", suggested_content="  ")

    assert too_long.status_code == 422
    assert too_long.json()["error"]["details"][0]["field"] == "body.suggested_content"
    assert empty.status_code == 422


def test_expired_recommendations_cannot_be_approved(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    rec_id = _setup(client, auth_headers)["headline"]["id"]
    recommendation = db_session.get(ProfileRecommendation, rec_id)
    assert recommendation is not None
    recommendation.expires_at = utc_now() - timedelta(minutes=1)
    db_session.commit()

    response = _decide(client, auth_headers, rec_id, "approve")

    assert response.status_code == 409
    assert response.json()["error"]["details"][0]["message"] == "expired"


def test_list_filters_by_status_and_section(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    created = _setup(client, auth_headers)
    _decide(client, auth_headers, created["headline"]["id"], "reject")

    pending = client.get(RECOMMENDATIONS, headers=auth_headers, params={"status": "pending"})
    headlines = client.get(RECOMMENDATIONS, headers=auth_headers, params={"section": "headline"})
    invalid = client.get(RECOMMENDATIONS, headers=auth_headers, params={"section": "summary"})

    assert [r["section"] for r in pending.json()["data"]] == ["key_skills"]
    assert pending.json()["meta"]["total"] == 1
    assert [r["status"] for r in headlines.json()["data"]] == ["rejected"]
    assert invalid.status_code == 422


def test_refused_verified_skill_change_becomes_a_draft(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    skill_id = _skill(client, auth_headers, "Python", verified=True)

    refused = client.patch(
        f"{SKILLS}/{skill_id}", headers=auth_headers, json={"proficiency": "expert"}
    )
    repeated = client.patch(
        f"{SKILLS}/{skill_id}", headers=auth_headers, json={"proficiency": "expert"}
    )

    assert refused.status_code == 409
    details = refused.json()["error"]["details"]
    assert details[1]["field"] == "recommendation_id"
    # The same refused change reuses the pending draft.
    assert repeated.json()["error"]["details"][1]["message"] == details[1]["message"]
    draft = client.get(f"{RECOMMENDATIONS}/{details[1]['message']}", headers=auth_headers)
    data = draft.json()["data"]
    assert (data["section"], data["entity_id"]) == ("verified_skill", skill_id)
    assert data["proposed_changes"] == {"proficiency": "expert"}
    assert data["suggested_content"] == "proficiency: expert"
    assert data["original_content"] == "proficiency: -"


def test_approving_a_verified_skill_draft_applies_it(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    skill_id = _skill(client, auth_headers, "Python", verified=True)
    refused = client.patch(f"{SKILLS}/{skill_id}", headers=auth_headers, json={"name": "Python 3"})
    rec_id = refused.json()["error"]["details"][1]["message"]

    approved = _decide(client, auth_headers, rec_id, "approve")

    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["update"] is None  # applied locally, nothing queued
    skill = db_session.get(Skill, skill_id)
    assert skill is not None
    db_session.refresh(skill)
    assert (skill.name, skill.verification_status) == ("Python 3", "verified")
    events = db_session.scalars(select(AuditEvent.event_type)).all()
    assert {"skill.change_blocked", "recommendation.created", "skill.change_approved"} <= set(
        events
    )


def test_a_verified_skill_draft_cannot_be_edited_or_take_a_used_name(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    skill_id = _skill(client, auth_headers, "Python", verified=True)
    rec_id = client.patch(f"{SKILLS}/{skill_id}", headers=auth_headers, json={"name": "Go"}).json()[
        "error"
    ]["details"][1]["message"]
    _skill(client, auth_headers, "Go")

    edit = _decide(client, auth_headers, rec_id, "edit", suggested_content="name: Rust")
    approve = _decide(client, auth_headers, rec_id, "approve")

    assert edit.status_code == 409
    assert approve.status_code == 409
    pending = client.get(f"{RECOMMENDATIONS}/{rec_id}", headers=auth_headers).json()["data"]
    assert pending["status"] == "pending"  # the failed approval changed nothing


def test_audit_holds_no_suggestion_text(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    created = _setup(client, auth_headers)
    _decide(client, auth_headers, created["headline"]["id"], "approve")

    events = db_session.scalars(select(AuditEvent)).all()
    text = " ".join(f"{e.summary} {e.event_metadata}" for e in events)
    assert "optimizer.evaluated" in {e.event_type for e in events}
    assert "LangGraph" not in text
    assert "AI Engineer" not in text
