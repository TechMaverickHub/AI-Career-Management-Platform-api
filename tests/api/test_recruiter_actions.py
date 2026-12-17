from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent

RECRUITERS = "/api/v1/recruiters"
MESSAGE = "Please send your resume by Friday. Can we schedule a call on 20 Dec?"
TUESDAY = datetime(2026, 12, 15, 10, 0, tzinfo=UTC).isoformat()


@pytest.fixture
def recruiter_id(client: TestClient, auth_headers: dict[str, str]) -> str:
    response = client.post(RECRUITERS, headers=auth_headers, json={"name": "Asha Rao"})
    return response.json()["data"]["id"]


def _log(
    client: TestClient, headers: dict[str, str], recruiter_id: str, **body: Any
) -> dict[str, Any]:
    payload = {"interaction_type": "email", "interaction_date": TUESDAY} | body
    response = client.post(
        f"{RECRUITERS}/{recruiter_id}/interactions", headers=headers, json=payload
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _decide(
    client: TestClient, headers: dict[str, str], recruiter_id: str, interaction_id: str, action: str
) -> Any:
    url = f"{RECRUITERS}/{recruiter_id}/interactions/{interaction_id}/actions/{action}"
    return client.post(url, headers=headers)


@pytest.mark.parametrize("action", ["confirm", "dismiss"])
def test_decisions_need_authentication(client: TestClient, action: str) -> None:
    assert client.post(f"{RECRUITERS}/r/interactions/i/actions/{action}").status_code == 401


def test_logging_a_message_proposes_its_actions(
    client: TestClient, auth_headers: dict[str, str], recruiter_id: str, app: FastAPI
) -> None:
    interaction = _log(client, auth_headers, recruiter_id, message=MESSAGE)

    assert interaction["confirmation_status"] == "pending"
    assert interaction["extracted_actions"] == [
        {
            "type": "send_resume",
            "due_date": "2026-12-18",
            "evidence": "Please send your resume by Friday.",
        },
        {
            "type": "schedule_call",
            "due_date": "2026-12-20",
            "evidence": "Can we schedule a call on 20 Dec?",
        },
    ]
    assert all(provider.requests == [] for provider in app.state.llm_providers.values())


def test_no_message_or_nothing_found_means_none(
    client: TestClient, auth_headers: dict[str, str], recruiter_id: str
) -> None:
    quiet = _log(client, auth_headers, recruiter_id, message="Nice chatting, all the best.")
    empty = _log(client, auth_headers, recruiter_id, interaction_type="call")

    assert (quiet["confirmation_status"], quiet["extracted_actions"]) == ("none", [])
    assert empty["confirmation_status"] == "none"
    refused = _decide(client, auth_headers, recruiter_id, quiet["id"], "confirm")
    assert refused.status_code == 409
    assert refused.json()["error"]["details"][0]["message"] == "none"


def test_confirming_sets_the_follow_up_to_the_earliest_due_date(
    client: TestClient, auth_headers: dict[str, str], recruiter_id: str
) -> None:
    interaction = _log(client, auth_headers, recruiter_id, message=MESSAGE)

    confirmed = _decide(client, auth_headers, recruiter_id, interaction["id"], "confirm")

    data = confirmed.json()["data"]
    assert (data["confirmation_status"], data["next_follow_up"]) == ("confirmed", "2026-12-18")
    again = _decide(client, auth_headers, recruiter_id, interaction["id"], "dismiss")
    assert again.status_code == 409


def test_confirming_keeps_a_follow_up_the_user_set(
    client: TestClient, auth_headers: dict[str, str], recruiter_id: str
) -> None:
    interaction = _log(
        client, auth_headers, recruiter_id, message=MESSAGE, next_follow_up="2026-12-17"
    )

    data = _decide(client, auth_headers, recruiter_id, interaction["id"], "confirm").json()["data"]

    assert data["next_follow_up"] == "2026-12-17"


def test_dismissing_changes_nothing_else(
    client: TestClient, auth_headers: dict[str, str], recruiter_id: str
) -> None:
    interaction = _log(client, auth_headers, recruiter_id, message=MESSAGE)

    data = _decide(client, auth_headers, recruiter_id, interaction["id"], "dismiss").json()["data"]

    assert (data["confirmation_status"], data["next_follow_up"]) == ("dismissed", None)
    assert len(data["extracted_actions"]) == 2
    listed = client.get(f"{RECRUITERS}/{recruiter_id}/interactions", headers=auth_headers)
    assert listed.json()["data"][0]["confirmation_status"] == "dismissed"


def test_unknown_or_foreign_interactions_are_404(
    client: TestClient, auth_headers: dict[str, str], recruiter_id: str
) -> None:
    interaction = _log(client, auth_headers, recruiter_id, message=MESSAGE)
    other = client.post(RECRUITERS, headers=auth_headers, json={"name": "Other"}).json()["data"]

    assert (
        _decide(client, auth_headers, other["id"], interaction["id"], "confirm").status_code == 404
    )
    assert _decide(client, auth_headers, recruiter_id, "missing", "confirm").status_code == 404


def test_the_audit_never_holds_the_message(
    client: TestClient, auth_headers: dict[str, str], recruiter_id: str, db_session: Session
) -> None:
    interaction = _log(client, auth_headers, recruiter_id, message=MESSAGE)
    _decide(client, auth_headers, recruiter_id, interaction["id"], "confirm")

    events = db_session.scalars(select(AuditEvent)).all()

    extracted = next(e for e in events if e.event_type == "recruiter.actions_extracted")
    assert extracted.event_metadata == {"count": 2, "types": ["send_resume", "schedule_call"]}
    assert "recruiter.actions_confirmed" in {e.event_type for e in events}
    text = " ".join(f"{e.summary} {e.event_metadata}" for e in events)
    assert "resume by Friday" not in text and "Asha" not in text
