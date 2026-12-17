from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.learning import LearningActivity
from app.models.skill import Skill

ACTIVITIES = "/api/v1/learning/activities"
OVERVIEW = "/api/v1/dashboard/overview"
TITLE = "LangGraph course"


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _skill(client: TestClient, headers: dict[str, str], name: str = "LangGraph") -> str:
    response = client.post("/api/v1/skills", headers=headers, json={"name": name})
    return response.json()["data"]["id"]


def _create(client: TestClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = client.post(ACTIVITIES, headers=headers, json={"activity": TITLE} | body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _patch(client: TestClient, headers: dict[str, str], activity_id: str, **body: Any) -> Any:
    return client.patch(f"{ACTIVITIES}/{activity_id}", headers=headers, json=body)


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", ACTIVITIES), ("post", ACTIVITIES), ("patch", f"{ACTIVITIES}/x")],
)
def test_learning_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code == 401


def test_create_defaults_and_skill_link(client: TestClient, auth_headers: dict[str, str]) -> None:
    skill_id = _skill(client, auth_headers)

    plain = _create(client, auth_headers)
    linked = _create(
        client,
        auth_headers,
        activity="Build an agent",
        skill_id=skill_id,
        status="in_progress",
        hours_spent=3.5,
        evidence="https://github.com/x/agent",
    )

    assert (plain["status"], plain["hours_spent"], plain["skill"]) == ("planned", 0.0, None)
    assert plain["completed_at"] is None
    assert linked["skill"] == {
        "id": skill_id,
        "name": "LangGraph",
        "verification_status": "unverified",
    }
    assert (linked["status"], linked["hours_spent"]) == ("in_progress", 3.5)


def test_creating_a_completed_activity_sets_completed_at(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    before = datetime.now(UTC)
    finished_on = _iso(datetime.now(UTC) - timedelta(days=30))

    now_completed = _create(client, auth_headers, status="completed")
    back_dated = _create(
        client, auth_headers, activity="Old book", status="completed", completed_at=finished_on
    )

    assert datetime.fromisoformat(now_completed["completed_at"]) >= before - timedelta(seconds=1)
    assert back_dated["completed_at"] == finished_on


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"activity": " "}, "body.activity"),
        ({"activity": "x" * 201}, "body.activity"),
        ({"status": "paused"}, "body.status"),
        ({"hours_spent": -1}, "body.hours_spent"),
        ({"hours_spent": 0.15}, "body.hours_spent"),
        ({"hours_spent": 10_000.5}, "body.hours_spent"),
        ({"evidence": "x" * 2001}, "body.evidence"),
        ({"completed_at": "2026-01-01T00:00:00Z"}, "body"),  # not completed
        ({"status": "completed", "completed_at": "2026-01-01T00:00:00"}, "body.completed_at"),
        ({"resource_url": "https://x.test"}, "body.resource_url"),
    ],
    ids=[
        "blank",
        "too-long",
        "status",
        "negative-hours",
        "two-decimals",
        "too-many-hours",
        "evidence-too-long",
        "completed-at-without-completed",
        "naive-completed-at",
        "unknown-field",
    ],
)
def test_invalid_activities_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    response = client.post(ACTIVITIES, headers=auth_headers, json={"activity": TITLE} | body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


def test_future_completion_is_rejected(client: TestClient, auth_headers: dict[str, str]) -> None:
    future = _iso(datetime.now(UTC) + timedelta(hours=1))

    response = client.post(
        ACTIVITIES,
        headers=auth_headers,
        json={"activity": TITLE, "status": "completed", "completed_at": future},
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == "body.completed_at"


def test_unknown_skill_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = client.post(
        ACTIVITIES, headers=auth_headers, json={"activity": TITLE, "skill_id": "nope"}
    )
    activity = _create(client, auth_headers)
    patched = _patch(client, auth_headers, activity["id"], skill_id="nope", hours_spent=2)

    assert created.status_code == 404
    assert created.json()["error"]["message"] == "Skill not found."
    assert patched.status_code == 404
    unchanged = client.get(ACTIVITIES, headers=auth_headers).json()["data"][0]
    assert unchanged["hours_spent"] == 0.0


def test_progress_update_changes_only_the_fields_sent(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    skill_id = _skill(client, auth_headers)
    activity = _create(client, auth_headers, skill_id=skill_id, evidence="notes")

    response = _patch(
        client, auth_headers, activity["id"], status="in_progress", hours_spent=4.5, evidence=None
    )

    assert response.status_code == 200
    updated = response.json()["data"]
    assert (updated["status"], updated["hours_spent"], updated["evidence"]) == (
        "in_progress",
        4.5,
        None,
    )
    assert updated["skill"]["id"] == skill_id
    assert updated["activity"] == TITLE


def test_completing_then_reopening_keeps_completed_at_in_step(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    activity = _create(client, auth_headers, status="in_progress")

    completed = _patch(client, auth_headers, activity["id"], status="completed").json()["data"]
    same_again = _patch(
        client, auth_headers, activity["id"], status="completed", hours_spent=9
    ).json()["data"]
    corrected_to = _iso(datetime.now(UTC) - timedelta(days=2))
    corrected = _patch(client, auth_headers, activity["id"], completed_at=corrected_to).json()[
        "data"
    ]
    reopened = _patch(client, auth_headers, activity["id"], status="in_progress").json()["data"]

    assert completed["completed_at"] is not None
    assert same_again["completed_at"] == completed["completed_at"]  # not reset by a re-send
    assert corrected["completed_at"] == corrected_to
    assert reopened["completed_at"] is None


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"activity": None}, "body"),
        ({"status": None}, "body"),
        ({"hours_spent": None}, "body"),
        ({"completed_at": "2026-01-01T00:00:00Z"}, "body.completed_at"),  # still planned
        ({"id": "other"}, "body.id"),
    ],
    ids=[
        "null-activity",
        "null-status",
        "null-hours",
        "completed-at-while-planned",
        "unknown-field",
    ],
)
def test_invalid_updates_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    activity = _create(client, auth_headers)

    response = _patch(client, auth_headers, activity["id"], **body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


def test_unknown_activity_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = _patch(client, auth_headers, "nope", hours_spent=1)

    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Learning activity not found."


def test_status_moves_and_edits_are_audited_without_user_text(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    activity = _create(client, auth_headers, activity="Secret plan course")
    _patch(client, auth_headers, activity["id"], status="completed", evidence="private notes")

    events = [
        (e.event_type, e.event_metadata, e.summary)
        for e in db_session.scalars(select(AuditEvent).order_by(AuditEvent.created_at))
        if e.event_type.startswith("learning.")
    ]

    assert [(t, m) for t, m, _ in events] == [
        ("learning.activity_added", {}),
        ("learning.status_changed", {"from": "planned", "to": "completed"}),
        ("learning.activity_updated", {"fields": ["evidence"]}),
    ]
    assert not any("Secret" in s or "private" in s for _, _, s in events)


def test_deleting_a_skill_keeps_its_activities(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    skill_id = _skill(client, auth_headers)
    activity = _create(client, auth_headers, skill_id=skill_id)

    db_session.delete(db_session.get(Skill, skill_id))
    db_session.commit()
    db_session.expire_all()

    kept = db_session.get(LearningActivity, activity["id"])
    assert kept is not None
    assert kept.skill_id is None


@pytest.fixture
def activities(client: TestClient, auth_headers: dict[str, str]) -> dict[str, str]:
    skill_id = _skill(client, auth_headers)
    ids = {
        "alpha": _create(
            client,
            auth_headers,
            activity="alpha course",
            hours_spent=10,
            status="completed",
            completed_at=_iso(datetime.now(UTC) - timedelta(days=3)),
        )["id"],
        "beta": _create(
            client,
            auth_headers,
            activity="Beta book",
            hours_spent=2.5,
            skill_id=skill_id,
            status="in_progress",
        )["id"],
        "gamma": _create(client, auth_headers, activity="Gamma practice", skill_id=skill_id)["id"],
    }
    _patch(client, auth_headers, ids["alpha"], evidence="touched last")
    return ids | {"skill": skill_id}


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, ["alpha", "gamma", "beta"]),
        ({"sort": "activity"}, ["alpha", "beta", "gamma"]),
        ({"sort": "-hours_spent"}, ["alpha", "beta", "gamma"]),
        ({"sort": "hours_spent"}, ["gamma", "beta", "alpha"]),
        # Only alpha is completed; the others have no date and go last, so only the
        # first place is fixed (the test compares a prefix).
        ({"sort": "completed_at"}, ["alpha"]),
        ({"sort": "-completed_at"}, ["alpha"]),
        ({"status": "in_progress"}, ["beta"]),
        ({"skill_id": "SKILL"}, ["gamma", "beta"]),
    ],
)
def test_list_filters_and_sorts(
    client: TestClient,
    auth_headers: dict[str, str],
    activities: dict[str, str],
    params: dict[str, Any],
    expected: list[str],
) -> None:
    names = {v: k for k, v in activities.items()}
    query = {k: activities["skill"] if v == "SKILL" else v for k, v in params.items()}

    response = client.get(ACTIVITIES, headers=auth_headers, params=query)

    assert response.status_code == 200, response.text
    got = [names[a["id"]] for a in response.json()["data"]]
    assert got[: len(expected)] == expected


def test_list_is_paginated_and_rejects_bad_parameters(
    client: TestClient, auth_headers: dict[str, str], activities: dict[str, str]
) -> None:
    page = client.get(ACTIVITIES, headers=auth_headers, params={"page": 2, "page_size": 2})

    assert page.json()["meta"] == {"page": 2, "page_size": 2, "total": 3}
    assert len(page.json()["data"]) == 1
    for bad in ({"sort": "status"}, {"status": "paused"}, {"page": 0}):
        assert client.get(ACTIVITIES, headers=auth_headers, params=bad).status_code == 422


@pytest.mark.usefixtures("activities")
def test_dashboard_reports_learning(client: TestClient, auth_headers: dict[str, str]) -> None:
    section = client.get(OVERVIEW, headers=auth_headers).json()["data"]["learning"]

    assert section == {
        "by_status": {"planned": 1, "in_progress": 1, "completed": 1, "dropped": 0},
        "hours_total": 12.5,
    }
