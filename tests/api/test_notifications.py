from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli import main
from app.core.config import Settings
from app.models.audit import AuditEvent
from app.services import reminder_service
from app.services.notification_service import NewNotification, notify

NOTIFICATIONS = "/api/v1/notifications"
APPLICATIONS = "/api/v1/applications"
INTERVIEWS = "/api/v1/interviews"
OVERVIEW = "/api/v1/dashboard/overview"


def _in_hours(hours: float) -> str:
    moment = datetime.now(UTC) + timedelta(hours=hours)
    return moment.isoformat().replace("+00:00", "Z")


def _days_ago(days: int) -> str:
    return (date.today() - timedelta(days=days)).isoformat()


def _application(
    client: TestClient, headers: dict[str, str], company: str = "Acme", **body: Any
) -> str:
    payload = {"company_name": company, "role": "AI Engineer", "status": "applied"} | body
    response = client.post(APPLICATIONS, headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def _interview(
    client: TestClient, headers: dict[str, str], application_id: str, round_number: int, **body: Any
) -> str:
    payload = {"application_id": application_id, "round": round_number, "interview_type": "hr"}
    response = client.post(INTERVIEWS, headers=headers, json=payload | body)
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def _listed(client: TestClient, headers: dict[str, str], **params: Any) -> list[dict[str, Any]]:
    response = client.get(NOTIFICATIONS, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()["data"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", NOTIFICATIONS),
        ("patch", f"{NOTIFICATIONS}/x/read"),
        ("post", f"{NOTIFICATIONS}/read-all"),
    ],
)
def test_notification_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def test_there_is_no_create_endpoint(client: TestClient, auth_headers: dict[str, str]) -> None:
    body = {"notification_type": "follow_up_due", "title": "x", "message": "y"}

    assert client.post(NOTIFICATIONS, headers=auth_headers, json=body).status_code == 405


def test_notify_with_a_used_key_creates_nothing(db_session: Session) -> None:
    new = NewNotification("follow_up_due", "T", "M", idempotency_key="k1")

    first = notify(db_session, new)
    again = notify(db_session, new)
    unkeyed = [notify(db_session, NewNotification("follow_up_due", "T", "M")) for _ in range(2)]

    assert first is not None
    assert again is None
    assert all(n is not None for n in unkeyed)  # one-offs need no key


def test_reminders_cover_due_follow_ups_and_interviews_within_a_day(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    due = _application(client, auth_headers, next_follow_up=_days_ago(1))
    _application(
        client, auth_headers, "Later", next_follow_up=(date.today() + timedelta(1)).isoformat()
    )
    closed = _application(client, auth_headers, "Closed", next_follow_up=_days_ago(2))
    client.patch(f"{APPLICATIONS}/{closed}", headers=auth_headers, json={"status": "rejected"})
    soon = _interview(client, auth_headers, due, 1, scheduled_at=_in_hours(2))
    _interview(client, auth_headers, due, 2, scheduled_at=_in_hours(30))
    _interview(client, auth_headers, due, 3, scheduled_at=_in_hours(-2))
    _interview(client, auth_headers, due, 4)  # unscheduled

    counts = reminder_service.generate_reminders(db_session)

    assert (counts.follow_up_due, counts.interview_upcoming) == (1, 1)
    listed = {n["entity_id"]: n for n in _listed(client, auth_headers)}
    assert set(listed) == {due, soon}
    follow_up, interview = listed[due], listed[soon]
    assert (follow_up["notification_type"], follow_up["priority"]) == ("follow_up_due", "normal")
    assert follow_up["title"] == "Follow up with Acme"
    assert follow_up["entity_type"] == "application"
    assert (interview["notification_type"], interview["priority"]) == (
        "interview_upcoming",
        "high",
    )
    assert "round 1 (hr)" in interview["message"]
    assert interview["channel"] == "in_app"
    assert interview["read_at"] is None


def test_rerunning_reminders_creates_nothing_until_a_date_moves(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    application_id = _application(client, auth_headers, next_follow_up=_days_ago(3))
    interview_id = _interview(client, auth_headers, application_id, 1, scheduled_at=_in_hours(3))
    reminder_service.generate_reminders(db_session)

    rerun = reminder_service.generate_reminders(db_session)
    client.patch(
        f"{APPLICATIONS}/{application_id}",
        headers=auth_headers,
        json={"next_follow_up": date.today().isoformat()},
    )
    client.patch(
        f"{INTERVIEWS}/{interview_id}", headers=auth_headers, json={"scheduled_at": _in_hours(5)}
    )
    moved = reminder_service.generate_reminders(db_session)

    assert (rerun.follow_up_due, rerun.interview_upcoming) == (0, 0)
    assert (moved.follow_up_due, moved.interview_upcoming) == (1, 1)
    assert len(_listed(client, auth_headers)) == 4


def test_reminder_runs_are_audited_with_counts_only(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    _application(client, auth_headers, "Secretco", next_follow_up=_days_ago(1))

    reminder_service.generate_reminders(db_session)

    event = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "notifications.generated")
    ).one()
    assert event.event_metadata == {"follow_up_due": 1, "interview_upcoming": 0}
    assert "Secretco" not in event.summary


def test_send_reminders_command(
    client: TestClient,
    auth_headers: dict[str, str],
    settings: Settings,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _application(client, auth_headers, next_follow_up=_days_ago(1))

    code = main(["send-reminders"], settings)

    assert code == 0
    assert capsys.readouterr().out.strip() == "Reminders added: 1 follow-up, 0 interview."
    assert len(_listed(client, auth_headers)) == 1


@pytest.fixture
def notifications(db_session: Session) -> dict[str, str]:
    # Distinct times: rows made in a row can share created_at on a coarse clock (Windows).
    start = datetime.now(UTC) - timedelta(minutes=10)
    ids = {}
    for minute, (name, priority, kind) in enumerate(
        [
            ("first", "normal", "follow_up_due"),
            ("second", "high", "interview_upcoming"),
            ("third", "low", "follow_up_due"),
        ]
    ):
        notification = notify(db_session, NewNotification(kind, name, "m", priority=priority))
        assert notification is not None
        notification.created_at = start + timedelta(minutes=minute)
        ids[name] = notification.id
    db_session.commit()
    return ids


def test_list_is_newest_first_and_filters(
    client: TestClient, auth_headers: dict[str, str], notifications: dict[str, str]
) -> None:
    client.patch(f"{NOTIFICATIONS}/{notifications['second']}/read", headers=auth_headers)

    def titles(**params: Any) -> list[str]:
        return [n["title"] for n in _listed(client, auth_headers, **params)]

    assert titles() == ["third", "second", "first"]
    assert titles(read="false") == ["third", "first"]
    assert titles(read="true") == ["second"]
    assert titles(priority="high") == ["second"]
    assert titles(notification_type="follow_up_due") == ["third", "first"]


def test_list_is_paginated_and_rejects_bad_parameters(
    client: TestClient, auth_headers: dict[str, str], notifications: dict[str, str]
) -> None:
    page = client.get(NOTIFICATIONS, headers=auth_headers, params={"page": 2, "page_size": 2})

    assert page.json()["meta"] == {"page": 2, "page_size": 2, "total": 3}
    assert [n["title"] for n in page.json()["data"]] == ["first"]
    for bad in ({"priority": "urgent"}, {"read": "maybe"}, {"notification_type": "x"}):
        assert client.get(NOTIFICATIONS, headers=auth_headers, params=bad).status_code == 422


def test_mark_read_keeps_the_first_read_time(
    client: TestClient, auth_headers: dict[str, str], notifications: dict[str, str]
) -> None:
    path = f"{NOTIFICATIONS}/{notifications['first']}/read"

    first = client.patch(path, headers=auth_headers)
    again = client.patch(path, headers=auth_headers)

    assert first.status_code == 200
    assert first.json()["data"]["read_at"] is not None
    assert again.json()["data"]["read_at"] == first.json()["data"]["read_at"]


def test_mark_read_unknown_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.patch(f"{NOTIFICATIONS}/nope/read", headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Notification not found."


def test_read_all_counts_only_unread_and_updates_the_dashboard(
    client: TestClient, auth_headers: dict[str, str], notifications: dict[str, str]
) -> None:
    client.patch(f"{NOTIFICATIONS}/{notifications['first']}/read", headers=auth_headers)
    before = client.get(OVERVIEW, headers=auth_headers).json()["data"]["notifications"]

    first = client.post(f"{NOTIFICATIONS}/read-all", headers=auth_headers)
    again = client.post(f"{NOTIFICATIONS}/read-all", headers=auth_headers)
    after = client.get(OVERVIEW, headers=auth_headers).json()["data"]["notifications"]

    assert before == {"unread": 2}
    assert first.json()["data"] == {"updated": 2}
    assert again.json()["data"] == {"updated": 0}
    assert after == {"unread": 0}
    assert _listed(client, auth_headers, read="false") == []
