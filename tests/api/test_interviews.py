from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.interview import Interview

INTERVIEWS = "/api/v1/interviews"
APPLICATIONS = "/api/v1/applications"
OVERVIEW = "/api/v1/dashboard/overview"


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _in(days: float) -> str:
    return _iso(datetime.now(UTC) + timedelta(days=days))


def _application(client: TestClient, headers: dict[str, str], company: str = "Acme") -> str:
    body = {"company_name": company, "role": "AI Engineer", "status": "applied"}
    response = client.post(APPLICATIONS, headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def _create(
    client: TestClient, headers: dict[str, str], application_id: str, **body: Any
) -> dict[str, Any]:
    payload = {"application_id": application_id, "round": 1, "interview_type": "technical"}
    response = client.post(INTERVIEWS, headers=headers, json=payload | body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _patch(client: TestClient, headers: dict[str, str], interview_id: str, **body: Any) -> Any:
    return client.patch(f"{INTERVIEWS}/{interview_id}", headers=headers, json=body)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", INTERVIEWS),
        ("post", INTERVIEWS),
        ("get", f"{INTERVIEWS}/x"),
        ("patch", f"{INTERVIEWS}/x"),
    ],
)
def test_interview_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code == 401


def test_create_returns_the_interview_with_its_application(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    application_id = _application(client, auth_headers)
    when = _in(3)

    interview = _create(
        client,
        auth_headers,
        application_id,
        scheduled_at=when,
        feedback="Went deep on RAG.",
        strengths=[" system design ", "System Design", "RAG"],
        next_actions=["Revise LangGraph checkpoints"],
    )

    assert interview["application"]["id"] == application_id
    assert interview["application"]["company"]["name"] == "Acme"
    assert (interview["application"]["role"], interview["application"]["status"]) == (
        "AI Engineer",
        "applied",
    )
    assert (interview["round"], interview["interview_type"]) == (1, "technical")
    assert interview["scheduled_at"] == when
    assert interview["strengths"] == ["system design", "RAG"]  # trimmed, de-duplicated
    assert interview["weaknesses"] == []


def test_adding_an_interview_does_not_move_the_application(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    application_id = _application(client, auth_headers)
    _create(client, auth_headers, application_id)

    application = client.get(f"{APPLICATIONS}/{application_id}", headers=auth_headers)

    assert application.json()["data"]["status"] == "applied"


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"round": 0}, "body.round"),
        ({"round": 21}, "body.round"),
        ({"interview_type": "coffee"}, "body.interview_type"),
        ({"scheduled_at": "2026-12-20T10:00:00"}, "body.scheduled_at"),
        ({"feedback": "x" * 5001}, "body.feedback"),
        ({"strengths": ["x" * 201]}, "body.strengths.0"),
        ({"weaknesses": [" "]}, "body.weaknesses"),
        ({"next_actions": [f"a{i}" for i in range(21)]}, "body.next_actions"),
        ({"status": "passed"}, "body.status"),
    ],
    ids=[
        "round-zero",
        "round-too-high",
        "type",
        "naive-datetime",
        "feedback-too-long",
        "item-too-long",
        "blank-item",
        "too-many-items",
        "unknown-field",
    ],
)
def test_invalid_interviews_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    payload = {"application_id": _application(client, auth_headers), "round": 1}
    payload |= {"interview_type": "hr"} | body

    response = client.post(INTERVIEWS, headers=auth_headers, json=payload)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


def test_unknown_application_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    body = {"application_id": "nope", "round": 1, "interview_type": "hr"}

    response = client.post(INTERVIEWS, headers=auth_headers, json=body)

    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Application not found."


def test_a_round_is_taken_once_per_application(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    first = _application(client, auth_headers)
    other = _application(client, auth_headers, company="Globex")
    _create(client, auth_headers, first, round=2)

    clash = client.post(
        INTERVIEWS,
        headers=auth_headers,
        json={"application_id": first, "round": 2, "interview_type": "hr"},
    )
    elsewhere = _create(client, auth_headers, other, round=2)

    assert clash.status_code == 409
    assert clash.json()["error"]["code"] == "CONFLICT"
    assert clash.json()["error"]["details"][0]["field"] == "body.round"
    assert elsewhere["round"] == 2


def test_details_and_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    interview = _create(client, auth_headers, _application(client, auth_headers))

    found = client.get(f"{INTERVIEWS}/{interview['id']}", headers=auth_headers)
    missing = client.get(f"{INTERVIEWS}/nope", headers=auth_headers)

    assert found.json()["data"] == interview
    assert missing.status_code == 404
    assert missing.json()["error"]["message"] == "Interview not found."


def test_update_changes_only_the_fields_sent(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    interview = _create(
        client, auth_headers, _application(client, auth_headers), scheduled_at=_in(1)
    )

    response = _patch(
        client,
        auth_headers,
        interview["id"],
        feedback="Strong on evals, weak on caching.",
        weaknesses=["prompt caching"],
        scheduled_at=None,
    )

    assert response.status_code == 200
    updated = response.json()["data"]
    assert updated["feedback"] == "Strong on evals, weak on caching."
    assert updated["weaknesses"] == ["prompt caching"]
    assert updated["scheduled_at"] is None  # unscheduled
    assert (updated["round"], updated["interview_type"]) == (1, "technical")


def test_round_changes_are_checked_against_other_rounds(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    application_id = _application(client, auth_headers)
    first = _create(client, auth_headers, application_id, round=1)
    _create(client, auth_headers, application_id, round=2)

    same = _patch(client, auth_headers, first["id"], round=1)
    taken = _patch(client, auth_headers, first["id"], round=2)
    free = _patch(client, auth_headers, first["id"], round=3)

    assert same.status_code == 200
    assert taken.status_code == 409
    assert free.json()["data"]["round"] == 3


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"round": None}, "body"),
        ({"interview_type": None}, "body"),
        ({"strengths": None}, "body"),
        ({"application_id": "other"}, "body.application_id"),
    ],
    ids=["null-round", "null-type", "null-list", "application-is-fixed"],
)
def test_invalid_updates_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    interview = _create(client, auth_headers, _application(client, auth_headers))

    response = _patch(client, auth_headers, interview["id"], **body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


def test_updating_an_unknown_interview_is_404(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    assert _patch(client, auth_headers, "nope", feedback="x").status_code == 404


def test_audit_records_types_and_fields_only(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    interview = _create(
        client, auth_headers, _application(client, auth_headers), feedback="Priya was kind"
    )
    _patch(client, auth_headers, interview["id"], feedback="Rahul asked about RAG", round=2)
    _patch(client, auth_headers, interview["id"])  # nothing sent: nothing recorded

    events = [
        (e.event_type, e.event_metadata, e.summary)
        for e in db_session.scalars(select(AuditEvent).order_by(AuditEvent.created_at))
        if e.event_type.startswith("interview.")
    ]

    assert [(t, m) for t, m, _ in events] == [
        ("interview.created", {"interview_type": "technical", "round": 1}),
        ("interview.updated", {"fields": ["feedback", "round"]}),
    ]
    assert not any("Priya" in s or "Rahul" in s for _, _, s in events)


def test_deleting_an_application_deletes_its_interviews(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    application_id = _application(client, auth_headers)
    interview = _create(client, auth_headers, application_id)

    deleted = client.delete(f"{APPLICATIONS}/{application_id}", headers=auth_headers)

    assert deleted.status_code in (200, 204)
    db_session.expire_all()
    assert db_session.get(Interview, interview["id"]) is None
    assert client.get(f"{INTERVIEWS}/{interview['id']}", headers=auth_headers).status_code == 404


@pytest.fixture
def interviews(client: TestClient, auth_headers: dict[str, str]) -> dict[str, str]:
    acme = _application(client, auth_headers)
    globex = _application(client, auth_headers, company="Globex")
    ids = {
        "past": _create(client, auth_headers, acme, round=1, scheduled_at=_in(-5))["id"],
        "soon": _create(
            client, auth_headers, acme, round=2, interview_type="system_design", scheduled_at=_in(1)
        )["id"],
        "later": _create(
            client, auth_headers, globex, round=1, interview_type="hr", scheduled_at=_in(9)
        )["id"],
        "unscheduled": _create(client, auth_headers, globex, round=2)["id"],
    }
    _patch(client, auth_headers, ids["soon"], feedback="touched last")
    return ids | {"acme": acme}


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, ["past", "soon", "later", "unscheduled"]),
        ({"sort": "-scheduled_at"}, ["later", "soon", "past", "unscheduled"]),
        ({"upcoming": "true"}, ["soon", "later"]),
        ({"application_id": "ACME"}, ["past", "soon"]),
        ({"interview_type": "hr"}, ["later"]),
        ({"sort": "-updated_at"}, ["soon"]),
        ({"sort": "-round", "application_id": "ACME"}, ["soon", "past"]),
    ],
)
def test_list_filters_and_sorts(
    client: TestClient,
    auth_headers: dict[str, str],
    interviews: dict[str, str],
    params: dict[str, Any],
    expected: list[str],
) -> None:
    names = {v: k for k, v in interviews.items()}
    query = {k: interviews["acme"] if v == "ACME" else v for k, v in params.items()}

    response = client.get(INTERVIEWS, headers=auth_headers, params=query)

    assert response.status_code == 200, response.text
    got = [names[i["id"]] for i in response.json()["data"]]
    # -updated_at only fixes the first place; the others compare whole lists.
    assert got[: len(expected)] == expected
    if params.get("sort") != "-updated_at":
        assert len(got) == len(expected)


def test_list_is_paginated_and_rejects_bad_parameters(
    client: TestClient, auth_headers: dict[str, str], interviews: dict[str, str]
) -> None:
    page = client.get(INTERVIEWS, headers=auth_headers, params={"page": 2, "page_size": 3})

    assert page.json()["meta"] == {"page": 2, "page_size": 3, "total": 4}
    assert len(page.json()["data"]) == 1
    for bad in ({"sort": "feedback"}, {"interview_type": "coffee"}, {"upcoming": "maybe"}):
        assert client.get(INTERVIEWS, headers=auth_headers, params=bad).status_code == 422


def test_dashboard_reports_interviews(
    client: TestClient, auth_headers: dict[str, str], interviews: dict[str, str]
) -> None:
    soon = client.get(f"{INTERVIEWS}/{interviews['soon']}", headers=auth_headers)

    section = client.get(OVERVIEW, headers=auth_headers).json()["data"]["interviews"]

    assert section == {
        "total": 4,
        "upcoming": 2,
        "next_scheduled_at": soon.json()["data"]["scheduled_at"],
    }


def test_dashboard_is_empty_without_interviews(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    section = client.get(OVERVIEW, headers=auth_headers).json()["data"]["interviews"]

    assert section == {"total": 0, "upcoming": 0, "next_scheduled_at": None}
