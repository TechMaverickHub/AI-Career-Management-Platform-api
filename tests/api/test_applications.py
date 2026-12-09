import json
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.company import Company

APPS = "/api/v1/applications"
JOBS = "/api/v1/jobs"
OVERVIEW = "/api/v1/dashboard/overview"
TODAY = date.today()
SECRET_NOTE = "Recruiter Priya said ₹40L is fine; call 9876543210"


def _job(client: TestClient, headers: dict[str, str], title: str = "AI Engineer") -> dict[str, Any]:
    body = {"title": title, "company_name": "Acme Corp", "description": f"{title} role."}
    return client.post(f"{JOBS}/import", headers=headers, json=body).json()["data"]


def _create(client: TestClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = client.post(APPS, headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _patch(client: TestClient, headers: dict[str, str], app_id: str, **body: Any) -> dict[str, Any]:
    response = client.patch(f"{APPS}/{app_id}", headers=headers, json=body)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _job_status(client: TestClient, headers: dict[str, str], job_id: str) -> str:
    return client.get(f"{JOBS}/{job_id}", headers=headers).json()["data"]["status"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", APPS),
        ("post", APPS),
        ("get", f"{APPS}/x"),
        ("patch", f"{APPS}/x"),
        ("delete", f"{APPS}/x"),
    ],
)
def test_application_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code == 401


def test_create_from_a_job_uses_its_company_and_title(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job = _job(client, auth_headers)

    created = _create(client, auth_headers, job_id=job["id"])

    assert created["job_id"] == job["id"]
    assert created["company"]["id"] == job["company"]["id"]
    assert created["role"] == "AI Engineer"
    assert created["status"] == "planned"
    assert created["application_date"] is None
    assert created["allowed_statuses"] == ["applied", "withdrawn"]
    assert _job_status(client, auth_headers, job["id"]) == "new"  # planned: not sent yet


def test_create_without_a_job_matches_the_company_by_name(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    _job(client, auth_headers)

    created = _create(
        client,
        auth_headers,
        company_name="  acme   CORP ",
        role="Staff ML Engineer",
        status="applied",
        resume_version="v3-ml",
        next_follow_up=str(TODAY + timedelta(days=7)),
        notes="Referred by a friend.",
    )

    assert created["job_id"] is None
    assert created["company"]["name"] == "Acme Corp"
    assert created["application_date"] == str(TODAY)  # sent, no date given: today
    assert len(db_session.scalars(select(Company)).all()) == 1


def test_sending_marks_the_job_applied_and_deleting_reverts_it(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job = _job(client, auth_headers)
    created = _create(client, auth_headers, job_id=job["id"])

    _patch(client, auth_headers, created["id"], status="applied")
    applied = _job_status(client, auth_headers, job["id"])
    deleted = client.delete(f"{APPS}/{created['id']}", headers=auth_headers)

    assert applied == "applied"
    assert deleted.status_code == 200
    assert deleted.json()["data"] is None
    assert _job_status(client, auth_headers, job["id"]) == "active"
    assert client.get(f"{APPS}/{created['id']}", headers=auth_headers).status_code == 404


def test_withdrawing_a_planned_application_leaves_the_job_unapplied(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job = _job(client, auth_headers)
    created = _create(client, auth_headers, job_id=job["id"])

    withdrawn = _patch(client, auth_headers, created["id"], status="withdrawn")

    assert withdrawn["application_date"] is None
    assert withdrawn["allowed_statuses"] == []
    assert _job_status(client, auth_headers, job["id"]) == "new"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({}, "body"),
        ({"company_name": "Acme"}, "body"),
        ({"role": "AI Engineer"}, "body"),
        ({"job_id": "x", "company_name": "Acme", "role": "R"}, "body"),
        ({"company_name": "Acme", "role": "   "}, "body.role"),
        ({"company_name": "Acme", "role": "R", "status": "hired"}, "body.status"),
        ({"company_name": "Acme", "role": "R", "notes": "x" * 5001}, "body.notes"),
        ({"company_name": "Acme", "role": "R", "match_score": 90}, "body.match_score"),
        (
            {"company_name": "Acme", "role": "R", "application_date": str(TODAY + timedelta(1))},
            "body.application_date",
        ),
    ],
    ids=[
        "empty",
        "company-without-role",
        "role-without-company",
        "job-and-company",
        "blank-role",
        "unknown-status",
        "notes-too-long",
        "unknown-field",
        "future-date",
    ],
)
def test_invalid_creates_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    response = client.post(APPS, headers=auth_headers, json=body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


def test_unknown_job_is_404_and_a_second_application_is_409(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job = _job(client, auth_headers)
    _create(client, auth_headers, job_id=job["id"])

    missing = client.post(APPS, headers=auth_headers, json={"job_id": "no-such-job"})
    again = client.post(APPS, headers=auth_headers, json={"job_id": job["id"]})

    assert missing.status_code == 404
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "CONFLICT"


def test_patch_changes_only_the_fields_sent(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    created = _create(
        client, auth_headers, company_name="Acme", role="R", notes="keep", resume_version="v1"
    )

    updated = _patch(client, auth_headers, created["id"], resume_version="v2", notes=None)

    assert updated["resume_version"] == "v2"
    assert updated["notes"] is None  # explicit null clears an optional field
    assert updated["role"] == "R"
    assert updated["status"] == "planned"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"status": None}, "body"),
        ({"role": None}, "body"),
        ({"job_id": "other"}, "body.job_id"),
        ({"application_date": str(TODAY + timedelta(days=1))}, "body.application_date"),
    ],
    ids=["null-status", "null-role", "job-is-fixed", "future-date"],
)
def test_invalid_patches_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    created = _create(client, auth_headers, company_name="Acme", role="R")

    response = client.patch(f"{APPS}/{created['id']}", headers=auth_headers, json=body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


def test_a_forbidden_status_move_is_a_conflict_and_changes_nothing(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    created = _create(client, auth_headers, company_name="Acme", role="R")

    response = client.patch(
        f"{APPS}/{created['id']}", headers=auth_headers, json={"status": "offer", "notes": "n"}
    )
    after = client.get(f"{APPS}/{created['id']}", headers=auth_headers).json()["data"]

    assert response.status_code == 409
    assert response.json()["error"] == {
        "code": "CONFLICT",
        "message": "Status change not allowed.",
        "details": [
            {
                "field": "body.status",
                "message": "cannot move from planned to offer; allowed: applied, withdrawn",
            }
        ],
    }
    assert (after["status"], after["notes"]) == ("planned", None)


def test_moving_through_the_pipeline_keeps_the_first_sent_date(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    sent_on = str(TODAY - timedelta(days=10))
    created = _create(client, auth_headers, company_name="Acme", role="R")

    _patch(client, auth_headers, created["id"], status="applied", application_date=sent_on)
    _patch(client, auth_headers, created["id"], status="applied")  # same status: no-op
    final = _patch(client, auth_headers, created["id"], status="interview")

    assert final["status"] == "interview"
    assert final["application_date"] == sent_on
    assert final["allowed_statuses"] == ["offer", "rejected", "withdrawn"]


def test_unknown_application_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    for method in ("get", "patch", "delete"):
        response = client.request(method, f"{APPS}/nope", headers=auth_headers, json={})
        assert response.status_code == 404
        assert response.json()["error"]["message"] == "Application not found."


def test_audit_events_record_changes_without_user_text(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    created = _create(client, auth_headers, company_name="Acme", role="Secret Role X")
    _patch(client, auth_headers, created["id"], status="applied", notes=SECRET_NOTE)
    client.delete(f"{APPS}/{created['id']}", headers=auth_headers)

    events = [
        e
        for e in db_session.scalars(select(AuditEvent).order_by(AuditEvent.created_at))
        if e.event_type.startswith("application.")
    ]

    assert [e.event_type for e in events] == [
        "application.created",
        "application.status_changed",
        "application.updated",
        "application.deleted",
    ]
    assert events[1].event_metadata == {"from": "planned", "to": "applied"}
    assert events[2].event_metadata == {"fields": ["notes"]}
    stored = json.dumps([[e.summary, e.event_metadata] for e in events])
    for forbidden in ("Secret Role", "Priya", "40L", "9876543210"):
        assert forbidden not in stored


@pytest.fixture
def pipeline(client: TestClient, auth_headers: dict[str, str]) -> dict[str, str]:
    overdue = str(TODAY - timedelta(days=1))
    ids = {
        "alpha": _create(
            client,
            auth_headers,
            company_name="Alpha",
            role="Backend",
            status="applied",
            application_date=str(TODAY - timedelta(days=5)),
            next_follow_up=overdue,
        )["id"],
        "beta": _create(
            client,
            auth_headers,
            company_name="Beta Labs",
            role="ai engineer",
            next_follow_up=str(TODAY + timedelta(days=3)),
        )["id"],
        "gamma": _create(
            client,
            auth_headers,
            company_name="Gamma",
            role="Data",
            status="rejected",
            application_date=str(TODAY - timedelta(days=9)),
            next_follow_up=str(TODAY - timedelta(days=2)),  # overdue, but final
        )["id"],
    }
    _patch(client, auth_headers, ids["beta"], notes="touched last")
    return ids


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, ["beta", "gamma", "alpha"]),
        ({"sort": "role"}, ["beta", "alpha", "gamma"]),
        ({"sort": "-role"}, ["gamma", "alpha", "beta"]),
        ({"sort": "application_date"}, ["gamma", "alpha", "beta"]),
        ({"sort": "-application_date"}, ["alpha", "gamma", "beta"]),
        ({"sort": "next_follow_up"}, ["gamma", "alpha", "beta"]),
        ({"status": "applied"}, ["alpha"]),
        ({"company": "LABS"}, ["beta"]),
        ({"follow_up_due": "true"}, ["alpha"]),  # gamma is overdue but final
    ],
)
def test_list_filters_and_sorts(
    client: TestClient,
    auth_headers: dict[str, str],
    pipeline: dict[str, str],
    params: dict[str, Any],
    expected: list[str],
) -> None:
    names = {app_id: name for name, app_id in pipeline.items()}
    response = client.get(APPS, headers=auth_headers, params=params)

    assert response.status_code == 200, response.text
    assert [names[a["id"]] for a in response.json()["data"]] == expected


@pytest.mark.usefixtures("pipeline")
def test_list_is_paginated_and_rejects_bad_parameters(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    page = client.get(APPS, headers=auth_headers, params={"page": 2, "page_size": 2})

    assert page.json()["meta"] == {"page": 2, "page_size": 2, "total": 3}
    assert len(page.json()["data"]) == 1
    for bad in ({"sort": "status"}, {"status": "hired"}, {"follow_up_due": "maybe"}):
        assert client.get(APPS, headers=auth_headers, params=bad).status_code == 422


@pytest.mark.usefixtures("pipeline")
def test_dashboard_counts_applications_and_due_follow_ups(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    section = client.get(OVERVIEW, headers=auth_headers).json()["data"]["applications"]

    assert section["total"] == 3
    assert section["follow_ups_due"] == 1
    assert section["by_status"]["applied"] == 1
    assert section["by_status"]["planned"] == 1
    assert section["by_status"]["rejected"] == 1
    assert section["by_status"]["accepted"] == 0
