from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.skill import Skill, SkillEvidence

SKILLS = "/api/v1/skills"
OVERVIEW = "/api/v1/dashboard/overview"
EVIDENCE = {
    "source_type": "project",
    "source_reference": "https://github.com/example/rag-service",
    "evidence_description": "Built and deployed a RAG service used by 40 analysts.",
}


def _create(client: TestClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = client.post(SKILLS, headers=headers, json={"name": "Python"} | body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _verify(
    client: TestClient, headers: dict[str, str], skill_id: str, **body: Any
) -> dict[str, Any]:
    response = client.post(f"{SKILLS}/{skill_id}/verify", headers=headers, json=EVIDENCE | body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _patch(client: TestClient, headers: dict[str, str], skill_id: str, **body: Any) -> Any:
    return client.patch(f"{SKILLS}/{skill_id}", headers=headers, json=body)


@pytest.fixture
def verified_skill(client: TestClient, auth_headers: dict[str, str]) -> dict[str, Any]:
    skill = _create(client, auth_headers, category="language", proficiency="advanced")
    return _verify(client, auth_headers, skill["id"])


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", SKILLS),
        ("post", SKILLS),
        ("patch", f"{SKILLS}/x"),
        ("post", f"{SKILLS}/x/verify"),
    ],
)
def test_skill_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code == 401


def test_create_starts_unverified_with_no_evidence(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    plain = _create(client, auth_headers, name="FastAPI")
    rated = _create(client, auth_headers, name="SQL", category="data", proficiency="expert")

    assert plain["verification_status"] == "unverified"
    assert plain["evidence_count"] == 0
    assert plain["last_assessed_at"] is None
    assert rated["proficiency"] == "expert"
    assert rated["last_assessed_at"] is not None  # a proficiency is an assessment


@pytest.mark.parametrize("duplicate", ["Python", " python ", "PYTHON"])
def test_duplicate_names_are_a_conflict(
    client: TestClient, auth_headers: dict[str, str], duplicate: str
) -> None:
    _create(client, auth_headers)

    response = client.post(SKILLS, headers=auth_headers, json={"name": duplicate})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"name": " "}, "body.name"),
        ({"name": "x" * 101}, "body.name"),
        ({"name": "Go", "proficiency": "guru"}, "body.proficiency"),
        ({"name": "Go", "category": "x" * 51}, "body.category"),
        ({"name": "Go", "verification_status": "verified"}, "body.verification_status"),
    ],
    ids=["blank", "too-long", "proficiency", "category-too-long", "status-not-settable"],
)
def test_invalid_skills_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    response = client.post(SKILLS, headers=auth_headers, json=body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


def test_unverified_skills_can_change_freely(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    skill = _create(client, auth_headers, category="language")

    response = _patch(
        client,
        auth_headers,
        skill["id"],
        name="Python 3",
        proficiency="intermediate",
        category=None,
    )

    assert response.status_code == 200
    updated = response.json()["data"]
    assert (updated["name"], updated["proficiency"], updated["category"]) == (
        "Python 3",
        "intermediate",
        None,
    )
    assert updated["last_assessed_at"] is not None


def test_renaming_onto_another_skill_is_a_conflict(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    _create(client, auth_headers, name="Docker")
    skill = _create(client, auth_headers, name="Kubernetes")

    clash = _patch(client, auth_headers, skill["id"], name="docker")
    own_case = _patch(client, auth_headers, skill["id"], name="KUBERNETES")

    assert clash.status_code == 409
    assert own_case.status_code == 200  # its own key is not a clash


def test_verify_records_evidence_and_marks_the_skill_verified(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    skill = _create(client, auth_headers)

    verified = _verify(client, auth_headers, skill["id"])
    stronger = _verify(
        client,
        auth_headers,
        skill["id"],
        source_type="certificate",
        source_reference=None,
        evidence_description="PCAP certification.",
    )

    assert verified["verification_status"] == "verified"
    assert verified["evidence_count"] == 1
    assert verified["evidence"][0]["source_reference"] == EVIDENCE["source_reference"]
    assert verified["last_assessed_at"] is not None
    assert stronger["evidence_count"] == 2
    assert [e["source_type"] for e in stronger["evidence"]] == ["project", "certificate"]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"source_type": "rumour"}, "body.source_type"),
        ({"evidence_description": ""}, "body.evidence_description"),
        ({"evidence_description": "x" * 2001}, "body.evidence_description"),
        ({"source_reference": "x" * 501}, "body.source_reference"),
        ({"verified_at": "2026-01-01T00:00:00Z"}, "body.verified_at"),
    ],
    ids=["source-type", "empty", "too-long", "reference-too-long", "unknown-field"],
)
def test_invalid_evidence_is_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    skill = _create(client, auth_headers)

    response = client.post(
        f"{SKILLS}/{skill['id']}/verify", headers=auth_headers, json=EVIDENCE | body
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"name": "Python 3"}, "body.name"),
        ({"proficiency": "expert"}, "body.proficiency"),
        ({"proficiency": None}, "body.proficiency"),
        ({"category": "backend", "name": "Py"}, "body.name"),  # refused entirely, not in part
    ],
    ids=["rename", "proficiency", "clear-proficiency", "mixed"],
)
def test_material_changes_to_a_verified_skill_need_approval(
    client: TestClient,
    auth_headers: dict[str, str],
    verified_skill: dict[str, Any],
    body: dict[str, Any],
    field: str,
) -> None:
    response = _patch(client, auth_headers, verified_skill["id"], **body)

    assert response.status_code == 409
    error = response.json()["error"]
    assert error["code"] == "APPROVAL_REQUIRED"
    assert error["details"][0]["field"] == field
    listed = client.get(SKILLS, headers=auth_headers).json()["data"][0]
    assert (listed["name"], listed["proficiency"], listed["category"]) == (
        "Python",
        "advanced",
        "language",
    )


def test_verified_skills_allow_category_and_unchanged_values(
    client: TestClient, auth_headers: dict[str, str], verified_skill: dict[str, Any]
) -> None:
    response = _patch(
        client,
        auth_headers,
        verified_skill["id"],
        category="backend",
        name="Python",  # the current values: not a change
        proficiency="advanced",
    )

    assert response.status_code == 200
    updated = response.json()["data"]
    assert updated["category"] == "backend"
    assert updated["verification_status"] == "verified"
    assert updated["evidence_count"] == 1


def test_verification_status_cannot_be_patched(
    client: TestClient, auth_headers: dict[str, str], verified_skill: dict[str, Any]
) -> None:
    response = _patch(client, auth_headers, verified_skill["id"], verification_status="unverified")

    assert response.status_code == 422


def test_refused_changes_are_audited(
    client: TestClient,
    auth_headers: dict[str, str],
    verified_skill: dict[str, Any],
    db_session: Session,
) -> None:
    _patch(client, auth_headers, verified_skill["id"], proficiency="expert", name="Py")

    events = [
        (e.event_type, e.event_metadata)
        for e in db_session.scalars(select(AuditEvent).order_by(AuditEvent.created_at))
        if e.event_type.startswith("skill.")
    ]

    assert events == [
        ("skill.created", {}),
        ("skill.verified", {"source_type": "project"}),
        ("skill.change_blocked", {"fields": ["name", "proficiency"]}),
    ]


def test_unknown_skill_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    patched = _patch(client, auth_headers, "nope", category="x")
    verified = client.post(f"{SKILLS}/nope/verify", headers=auth_headers, json=EVIDENCE)

    for response in (patched, verified):
        assert response.status_code == 404
        assert response.json()["error"]["message"] == "Skill not found."


def test_evidence_is_deleted_with_its_skill(
    client: TestClient,
    auth_headers: dict[str, str],
    verified_skill: dict[str, Any],
    db_session: Session,
) -> None:
    db_session.delete(db_session.get(Skill, verified_skill["id"]))
    db_session.commit()

    assert db_session.scalars(select(SkillEvidence)).all() == []


@pytest.fixture
def three_skills(client: TestClient, auth_headers: dict[str, str]) -> None:
    python = _create(client, auth_headers, name="Python", category="Language")
    sql = _create(client, auth_headers, name="sql", category="data")
    _create(client, auth_headers, name="Docker_100%", category="tool")
    _verify(client, auth_headers, python["id"])
    _verify(client, auth_headers, python["id"], evidence_description="Second project.")
    _verify(client, auth_headers, sql["id"])


@pytest.mark.usefixtures("three_skills")
@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, [("Docker_100%", 0), ("Python", 2), ("sql", 1)]),
        ({"sort": "-name"}, [("sql", 1), ("Python", 2), ("Docker_100%", 0)]),
        ({"sort": "-evidence_count"}, [("Python", 2), ("sql", 1), ("Docker_100%", 0)]),
        ({"sort": "evidence_count"}, [("Docker_100%", 0), ("sql", 1), ("Python", 2)]),
        ({"verification_status": "verified"}, [("Python", 2), ("sql", 1)]),
        ({"verification_status": "unverified"}, [("Docker_100%", 0)]),
        ({"category": "LANGUAGE"}, [("Python", 2)]),
        ({"category": "lang"}, []),  # exact category, not a substring
        ({"q": "PYT"}, [("Python", 2)]),
        ({"q": "%"}, [("Docker_100%", 0)]),
        ({"q": "_"}, [("Docker_100%", 0)]),
    ],
)
def test_list_counts_filters_and_sorts(
    client: TestClient,
    auth_headers: dict[str, str],
    params: dict[str, Any],
    expected: list[tuple[str, int]],
) -> None:
    response = client.get(SKILLS, headers=auth_headers, params=params)

    assert response.status_code == 200, response.text
    assert [(s["name"], s["evidence_count"]) for s in response.json()["data"]] == expected


@pytest.mark.usefixtures("three_skills")
def test_list_is_paginated_and_rejects_bad_parameters(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    page = client.get(SKILLS, headers=auth_headers, params={"page": 2, "page_size": 2})

    assert page.json()["meta"] == {"page": 2, "page_size": 2, "total": 3}
    assert [s["name"] for s in page.json()["data"]] == ["sql"]
    for bad in ({"sort": "category"}, {"verification_status": "pending"}):
        assert client.get(SKILLS, headers=auth_headers, params=bad).status_code == 422


@pytest.mark.usefixtures("three_skills")
def test_dashboard_counts_skills(client: TestClient, auth_headers: dict[str, str]) -> None:
    section = client.get(OVERVIEW, headers=auth_headers).json()["data"]["skills"]

    assert section == {"total": 3, "verified": 2}
