from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.telegram.client import IncomingMessage, TelegramError, TelegramLink
from app.models.audit import AuditEvent
from app.models.base import utc_now
from app.models.notification import Notification
from app.models.profile_optimizer import (
    ProfileApproval,
    ProfileRecommendation,
    ProfileUpdateQueueItem,
)
from tests.api.test_profile_optimizer import _setup
from tests.fakes import FakeTelegram

BASE = "/api/v1/telegram"
CHAT, USER = 4242, 9999


@pytest.fixture
def telegram(app: FastAPI) -> FakeTelegram:
    fake = FakeTelegram()
    app.state.telegram = TelegramLink(fake, CHAT, USER)
    return fake


def _message(update_id: int, text: str, **overrides: Any) -> IncomingMessage:
    values: dict[str, Any] = {
        "update_id": update_id,
        "chat_id": CHAT,
        "sender_id": USER,
        "date": int(utc_now().timestamp()),
        "text": text,
        "forwarded": False,
    } | overrides
    return IncomingMessage(**values)


def _notify(session: Session, kind: str, title: str, **values: Any) -> Notification:
    notification = Notification(
        notification_type=kind, title=title, message=f"{title} at Acme", **values
    )
    session.add(notification)
    session.commit()
    return notification


def _poll(client: TestClient, headers: dict[str, str]) -> dict[str, int]:
    response = client.post(f"{BASE}/poll", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


@pytest.mark.parametrize(
    ("method", "path"), [("get", "/status"), ("post", "/deliver"), ("post", "/poll")]
)
def test_endpoints_need_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, BASE + path).status_code == 401


def test_not_configured(client: TestClient, auth_headers: dict[str, str]) -> None:
    status = client.get(f"{BASE}/status", headers=auth_headers).json()["data"]

    assert status == {"configured": False, "last_polled_at": None, "last_delivered_at": None}
    for path in ("/deliver", "/poll"):
        response = client.post(BASE + path, headers=auth_headers)
        assert response.status_code == 409
        assert "TELEGRAM_BOT_TOKEN" in response.json()["error"]["message"]


def test_the_digest_has_counts_only_and_is_sent_once(
    client: TestClient, auth_headers: dict[str, str], telegram: FakeTelegram, db_session: Session
) -> None:
    _notify(db_session, "follow_up_due", "Follow up: Staff AI Engineer at Acme")
    _notify(db_session, "follow_up_due", "Follow up: ML Lead at Beta")
    _notify(db_session, "interview_upcoming", "Interview: Gamma")
    _notify(db_session, "follow_up_due", "Read already", read_at=utc_now())
    _notify(db_session, "follow_up_due", "Too old", created_at=utc_now() - timedelta(days=8))

    first = client.post(f"{BASE}/deliver", headers=auth_headers).json()["data"]
    second = client.post(f"{BASE}/deliver", headers=auth_headers).json()["data"]

    assert first == {"sent": True, "notifications": 3}
    assert second == {"sent": False, "notifications": 0}
    [(chat, text)] = telegram.sent
    assert chat == CHAT
    assert text.startswith("Career reminders: 2 follow-ups due, 1 interview in the next 24 hours.")
    for private in ("Acme", "Beta", "Gamma", "Staff AI Engineer"):
        assert private not in text
    status = client.get(f"{BASE}/status", headers=auth_headers).json()["data"]
    assert status["configured"] is True and status["last_delivered_at"] is not None


def test_a_failed_send_keeps_reminders_undelivered(
    client: TestClient, auth_headers: dict[str, str], telegram: FakeTelegram, db_session: Session
) -> None:
    _notify(db_session, "follow_up_due", "Follow up")
    telegram.fail_send = TelegramError("unavailable", "down")

    response = client.post(f"{BASE}/deliver", headers=auth_headers)
    telegram.fail_send = None
    retry = client.post(f"{BASE}/deliver", headers=auth_headers).json()["data"]

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "INTEGRATION_ERROR"
    assert error["details"] == [{"field": "telegram", "message": "unavailable"}]
    assert retry == {"sent": True, "notifications": 1}


@pytest.mark.parametrize(
    "overrides",
    [
        {"chat_id": 1},  # another chat
        {"sender_id": 1},  # another person in the chat
        {"forwarded": True},
        {"date": timedelta(minutes=-11)},  # stale
        {"date": timedelta(minutes=5)},  # from the future
    ],
)
def test_unverified_messages_are_ignored(
    client: TestClient,
    auth_headers: dict[str, str],
    telegram: FakeTelegram,
    overrides: dict[str, Any],
) -> None:
    if isinstance(overrides.get("date"), timedelta):
        # Relative to when the test runs, not when it was collected: a slow run would
        # otherwise turn "five minutes from now" into the past.
        overrides = {"date": int((utc_now() + overrides["date"]).timestamp())}
    pending = _setup(client, auth_headers)["headline"]
    telegram.updates = [_message(1, f"/approve {pending['id'][:8]}", **overrides)]

    result = _poll(client, auth_headers)

    assert result == {"received": 1, "accepted": 0, "ignored": 1}
    assert telegram.sent == []
    detail = client.get(
        f"/api/v1/profile-optimizer/recommendations/{pending['id']}", headers=auth_headers
    )
    assert detail.json()["data"]["status"] == "pending"


def test_pending_lists_sanitized_previews(
    client: TestClient, auth_headers: dict[str, str], telegram: FakeTelegram, db_session: Session
) -> None:
    created = _setup(client, auth_headers)
    db_session.add(
        ProfileRecommendation(
            section="career_memory",
            suggested_content="Expected salary 40 LPA, call me at 9876543210",
            reason="Remember this.",
            confidence=80,
            expires_at=utc_now() + timedelta(days=14),
            prompt_version="rules-1.0",
        )
    )
    db_session.commit()
    headline = db_session.get(ProfileRecommendation, created["headline"]["id"])
    headline.suggested_content = "AI Engineer | mail me@example.com"
    db_session.commit()
    telegram.updates = [_message(1, "/pending@MyBot")]

    _poll(client, auth_headers)

    [(_, text)] = telegram.sent
    assert f"{created['headline']['id'][:8]} headline: AI Engineer | mail [email]" in text
    assert "career_memory: open the app to review" in text
    assert "40 LPA" not in text and "9876543210" not in text


def test_approve_and_reject_by_reference(
    client: TestClient, auth_headers: dict[str, str], telegram: FakeTelegram, db_session: Session
) -> None:
    created = _setup(client, auth_headers)
    headline, skills = created["headline"]["id"], created["key_skills"]["id"]
    telegram.updates = [
        _message(1, f"/approve {headline[:8]}"),
        _message(2, f"/reject {skills[:8].upper()}"),
        _message(3, f"/approve {headline[:8]}"),  # decided already
    ]

    result = _poll(client, auth_headers)

    assert result == {"received": 3, "accepted": 3, "ignored": 0}
    replies = [text for _, text in telegram.sent]
    assert replies[:2] == ["headline approved.", "key_skills rejected."]
    assert replies[2].startswith("No single pending approval")
    decisions = db_session.scalars(select(ProfileApproval)).all()
    assert {(d.recommendation_id, d.decision, d.decided_by) for d in decisions} == {
        (headline, "approved", "telegram"),
        (skills, "rejected", "telegram"),
    }
    queued = db_session.scalars(select(ProfileUpdateQueueItem)).all()
    assert [item.recommendation_id for item in queued] == [headline]  # queued, not submitted


@pytest.mark.parametrize("text", ["/approve", "/approve ab", "/approve ../x", "/approve 00000000"])
def test_bad_references_decide_nothing(
    client: TestClient,
    auth_headers: dict[str, str],
    telegram: FakeTelegram,
    db_session: Session,
    text: str,
) -> None:
    _setup(client, auth_headers)
    telegram.updates = [_message(1, text)]

    _poll(client, auth_headers)

    assert db_session.scalars(select(ProfileApproval)).all() == []
    assert len(telegram.sent) == 1


def test_unknown_text_gets_help(
    client: TestClient, auth_headers: dict[str, str], telegram: FakeTelegram
) -> None:
    telegram.updates = [_message(1, "hello"), _message(2, "")]

    _poll(client, auth_headers)

    assert all(text.startswith("Commands:") for _, text in telegram.sent)


def test_each_update_is_handled_once(
    client: TestClient, auth_headers: dict[str, str], telegram: FakeTelegram, db_session: Session
) -> None:
    telegram.updates = [_message(5, "/help"), _message(6, "/help", chat_id=1)]

    _poll(client, auth_headers)
    second = _poll(client, auth_headers)

    assert telegram.offsets == [0, 7]
    assert second == {"received": 0, "accepted": 0, "ignored": 0}
    assert len(telegram.sent) == 1
    event = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "telegram.polled")
    ).first()
    assert event.event_metadata == {
        "received": 2,
        "accepted": 1,
        "ignored": 1,
        "commands": {"help": 1},
    }


def test_a_failed_poll_is_502(
    client: TestClient, auth_headers: dict[str, str], telegram: FakeTelegram
) -> None:
    telegram.fail_updates = TelegramError("unauthorized", "bad token")

    response = client.post(f"{BASE}/poll", headers=auth_headers)

    assert response.status_code == 502
    assert response.json()["error"]["details"] == [{"field": "telegram", "message": "unauthorized"}]


def test_a_failed_reply_keeps_the_decision_and_the_offset(
    client: TestClient, auth_headers: dict[str, str], telegram: FakeTelegram, db_session: Session
) -> None:
    headline = _setup(client, auth_headers)["headline"]["id"]
    telegram.updates = [_message(1, f"/approve {headline[:8]}")]
    telegram.fail_send = TelegramError("unavailable", "down")

    assert client.post(f"{BASE}/poll", headers=auth_headers).status_code == 502
    telegram.fail_send = None
    _poll(client, auth_headers)

    assert telegram.offsets == [0, 2]
    assert db_session.get(ProfileRecommendation, headline).status == "approved"
