from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.base import utc_now
from app.models.notification import Notification
from app.models.profile_optimizer import ProfileRecommendation, ProfileUpdateQueueItem
from tests.api.test_profile_optimizer import RECOMMENDATIONS, _setup

UPDATES = "/api/v1/profile-optimizer/updates"
SHA = "ab" * 32
VERIFICATION = {
    "screenshot_sha256": SHA,
    "screenshot_ref": "shot-001.png",
    "captured_at": "2026-12-15T10:00:00+05:30",
}


def _approve(client: TestClient, headers: dict[str, str], rec_id: str) -> dict[str, Any]:
    response = client.post(f"{RECOMMENDATIONS}/{rec_id}/approve", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]["update"]


def _act(client: TestClient, headers: dict[str, str], update_id: str, action: str, **body: Any):
    return client.post(f"{UPDATES}/{update_id}/{action}", headers=headers, json=body or None)


def _ok(client: TestClient, headers: dict[str, str], update_id: str, action: str, **body: Any):
    response = _act(client, headers, update_id, action, **body)
    assert response.status_code in (200, 201), response.text
    return response.json()["data"]


def _queued(client: TestClient, headers: dict[str, str]) -> str:
    """One approved headline: the day's first update, so it is queued."""
    created = _setup(client, headers)
    queued = _approve(client, headers, created["headline"]["id"])
    assert queued["status"] == "queued"
    return queued["id"]


def _pending_headline(session: Session, text: str) -> str:
    recommendation = ProfileRecommendation(
        section="headline",
        suggested_content=text,
        reason="Another wording.",
        confidence=70,
        prompt_version="rules-1.0",
        expires_at=utc_now() + timedelta(days=14),
    )
    session.add(recommendation)
    session.commit()
    return recommendation.id


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", ""),
        ("get", "/next"),
        ("get", "/x"),
        ("post", "/x/start"),
        ("post", "/x/filled"),
        ("post", "/x/saved"),
        ("post", "/x/retry"),
        ("post", "/x/cancel"),
        ("post", "/x/fail"),
        ("post", "/x/challenge"),
        ("post", "/x/verification"),
    ],
)
def test_endpoints_need_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, UPDATES + path).status_code == 401


def test_the_happy_path_ends_verified(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    update_id = _queued(client, auth_headers)

    nxt = client.get(f"{UPDATES}/next", headers=auth_headers).json()["data"]
    started = _ok(client, auth_headers, update_id, "start")
    filled = _ok(client, auth_headers, update_id, "filled")
    saved = _ok(client, auth_headers, update_id, "saved")
    verified = _ok(
        client, auth_headers, update_id, "verification", content_matched=True, **VERIFICATION
    )

    assert nxt["id"] == update_id
    assert [started["status"], filled["status"], saved["status"], verified["status"]] == [
        "local_revalidation",
        "ready_for_review",
        "user_saved",
        "verified",
    ]
    [record] = verified["verifications"]
    assert (record["screenshot_sha256"], record["screenshot_ref"], record["content_matched"]) == (
        SHA,
        "shot-001.png",
        True,
    )
    assert record["captured_at"].startswith("2026-12-15T04:30:00")  # stored in UTC
    assert verified["processed_at"] is not None and verified["failure_reason"] is None
    moves = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "profile_update.transitioned")
    ).all()
    assert [(m.event_metadata["from"], m.event_metadata["to"]) for m in moves] == [
        ("queued", "local_revalidation"),
        ("local_revalidation", "ready_for_review"),
        ("ready_for_review", "user_saved"),
        ("user_saved", "verified"),
    ]
    assert (
        _act(
            client, auth_headers, update_id, "verification", content_matched=True, **VERIFICATION
        ).status_code
        == 409
    )


def test_a_mismatch_fails_and_can_be_retried(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    update_id = _queued(client, auth_headers)
    for action in ("start", "filled", "saved"):
        _ok(client, auth_headers, update_id, action)

    failed = _ok(
        client, auth_headers, update_id, "verification", content_matched=False, **VERIFICATION
    )
    retried = _ok(client, auth_headers, update_id, "retry")

    assert failed["status"] == "failed"
    assert failed["failure_reason"] == "The saved profile does not show the approved content."
    assert retried["status"] == "queued" and retried["failure_reason"] is None


@pytest.mark.parametrize(
    ("action", "body"),
    [
        ("filled", {}),
        ("saved", {}),
        ("retry", {}),
        ("fail", {"reason": "x"}),
        ("challenge", {"kind": "otp"}),
        ("verification", {"content_matched": True, **VERIFICATION}),
    ],
)
def test_actions_out_of_order_are_409(
    client: TestClient, auth_headers: dict[str, str], action: str, body: dict[str, Any]
) -> None:
    update_id = _queued(client, auth_headers)

    response = _act(client, auth_headers, update_id, action, **body)

    assert response.status_code == 409
    assert response.json()["error"]["details"][0]["message"] == "queued"


def test_a_second_claim_is_refused(client: TestClient, auth_headers: dict[str, str]) -> None:
    update_id = _queued(client, auth_headers)
    _ok(client, auth_headers, update_id, "start")

    assert _act(client, auth_headers, update_id, "start").status_code == 409


def test_unknown_update_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert client.get(f"{UPDATES}/x", headers=auth_headers).status_code == 404
    assert _act(client, auth_headers, "x", "start").status_code == 404


def test_a_challenge_stops_keeps_and_notifies(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    update_id = _queued(client, auth_headers)
    _ok(client, auth_headers, update_id, "start")

    stopped = _ok(client, auth_headers, update_id, "challenge", kind="captcha")
    retried = _ok(client, auth_headers, update_id, "retry")

    assert stopped["status"] == "manual_action_required"
    assert stopped["failure_reason"] == "Stopped at a CAPTCHA."
    notification = db_session.scalars(select(Notification)).one()
    assert (notification.notification_type, notification.priority) == (
        "naukri_action_required",
        "high",
    )
    assert notification.entity_id == update_id
    assert retried["status"] == "queued"


def test_fail_reasons_are_sanitized(client: TestClient, auth_headers: dict[str, str]) -> None:
    update_id = _queued(client, auth_headers)
    _ok(client, auth_headers, update_id, "start")

    failed = _ok(
        client,
        auth_headers,
        update_id,
        "fail",
        reason="Page said: contact me@example.com " + "x" * 600,
    )

    assert failed["status"] == "failed"
    assert failed["failure_reason"].startswith("Page said: contact [email] ")
    assert len(failed["failure_reason"]) == 500


@pytest.mark.parametrize(
    "body",
    [
        {
            "screenshot_sha256": "AB" * 32,
            "content_matched": True,
            "captured_at": "2026-12-15T10:00:00Z",
        },
        {"screenshot_sha256": SHA, "content_matched": True, "captured_at": "2026-12-15T10:00:00"},
        {
            "screenshot_sha256": SHA,
            "content_matched": True,
            "captured_at": "2026-12-15T10:00:00Z",
            "image": "base64...",
        },
    ],
)
def test_verification_input_is_validated(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any]
) -> None:
    update_id = _queued(client, auth_headers)

    assert _act(client, auth_headers, update_id, "verification", **body).status_code == 422


def test_one_update_per_day_and_none_while_one_is_in_flight(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    created = _setup(client, auth_headers)
    first = _approve(client, auth_headers, created["headline"]["id"])
    waiting = _approve(client, auth_headers, created["key_skills"]["id"])
    assert waiting["status"] == "approved"

    still_first = client.get(f"{UPDATES}/next", headers=auth_headers).json()["data"]
    _ok(client, auth_headers, first["id"], "cancel")
    same_day = client.get(f"{UPDATES}/next", headers=auth_headers).json()["data"]
    db_session.execute(
        update(ProfileUpdateQueueItem).values(queued_at=utc_now() - timedelta(days=1))
    )
    db_session.commit()
    next_day = client.get(f"{UPDATES}/next", headers=auth_headers).json()["data"]

    assert still_first["id"] == first["id"]
    assert same_day is None  # today's slot was used, even though it was cancelled
    assert (next_day["id"], next_day["status"]) == (waiting["id"], "queued")


def test_a_newer_approval_makes_the_older_stale(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    update_id = _queued(client, auth_headers)
    newer = _approve(client, auth_headers, _pending_headline(db_session, "Senior AI Engineer"))

    stale = _ok(client, auth_headers, update_id, "start")

    assert newer["status"] == "approved"
    assert stale["status"] == "stale"
    assert stale["failure_reason"] == "A newer approved update for this section replaces this one."


def test_outdated_approvals_expire(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    update_id = _queued(client, auth_headers)
    db_session.execute(
        update(ProfileUpdateQueueItem).values(created_at=utc_now() - timedelta(days=15))
    )
    db_session.commit()

    nothing = client.get(f"{UPDATES}/next", headers=auth_headers).json()["data"]
    item = client.get(f"{UPDATES}/{update_id}", headers=auth_headers).json()["data"]

    assert nothing is None
    assert item["status"] == "expired"
    assert _act(client, auth_headers, update_id, "retry").status_code == 409


def test_list_filters_by_status(client: TestClient, auth_headers: dict[str, str]) -> None:
    update_id = _queued(client, auth_headers)

    queued = client.get(UPDATES, headers=auth_headers, params={"status": "queued"}).json()
    none = client.get(UPDATES, headers=auth_headers, params={"status": "verified"}).json()
    invalid = client.get(UPDATES, headers=auth_headers, params={"status": "saved"})

    assert [i["id"] for i in queued["data"]] == [update_id]
    assert queued["meta"]["total"] == 1
    assert none["data"] == []
    assert invalid.status_code == 422
