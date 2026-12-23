from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.base import utc_now
from app.models.question import Question

QUESTIONS = "/api/v1/questions"
TEXT = "What does the GIL do?"
ANSWER = "Lets one thread run Python bytecode at a time."


def _today():
    return utc_now().date()


def _create(client: TestClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = client.post(QUESTIONS, headers=headers, json={"question": TEXT} | body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _review(client: TestClient, headers: dict[str, str], question_id: str, result: str) -> Any:
    return client.post(
        f"{QUESTIONS}/{question_id}/review", headers=headers, json={"result": result}
    )


def _make_due(session: Session, question_id: str) -> None:
    session.get(Question, question_id).due_on = _today()
    session.commit()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", QUESTIONS),
        ("post", QUESTIONS),
        ("get", f"{QUESTIONS}/x"),
        ("patch", f"{QUESTIONS}/x"),
        ("delete", f"{QUESTIONS}/x"),
        ("post", f"{QUESTIONS}/x/review"),
    ],
)
def test_question_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code == 401


def test_a_new_question_is_due_today(client: TestClient, auth_headers: dict[str, str]) -> None:
    created = _create(client, auth_headers, answer=ANSWER)

    assert (created["box"], created["due_on"]) == (0, _today().isoformat())
    assert (created["review_count"], created["forgot_count"]) == (0, 0)
    assert (created["skill"], created["interview_id"]) == (None, None)


def test_knowing_a_card_spaces_it_further_each_time(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    question_id = _create(client, auth_headers)["id"]

    for box, days in [(1, 1), (2, 3), (3, 7), (4, 14), (5, 30), (5, 30)]:
        _make_due(db_session, question_id)
        data = _review(client, auth_headers, question_id, "knew").json()["data"]
        assert (data["box"], data["due_on"]) == (box, (_today() + timedelta(days)).isoformat())


def test_forgetting_a_card_brings_it_back_tomorrow(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    question_id = _create(client, auth_headers)["id"]
    _review(client, auth_headers, question_id, "knew")
    _make_due(db_session, question_id)

    data = _review(client, auth_headers, question_id, "forgot").json()["data"]

    assert (data["box"], data["due_on"]) == (0, (_today() + timedelta(1)).isoformat())
    assert (data["review_count"], data["forgot_count"]) == (2, 1)


def test_a_repeated_review_does_not_move_the_card_twice(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    question_id = _create(client, auth_headers)["id"]
    _review(client, auth_headers, question_id, "knew")

    again = _review(client, auth_headers, question_id, "knew")

    assert again.status_code == 409
    stored = client.get(f"{QUESTIONS}/{question_id}", headers=auth_headers).json()["data"]
    assert (stored["box"], stored["review_count"]) == (1, 1)


def test_list_due_and_filters(client: TestClient, auth_headers: dict[str, str]) -> None:
    skill = client.post("/api/v1/skills", headers=auth_headers, json={"name": "Python"})
    skill_id = skill.json()["data"]["id"]
    reviewed = _create(client, auth_headers, skill_id=skill_id)["id"]
    pending = _create(client, auth_headers, question="Explain REST", answer="100% stateless")["id"]
    _review(client, auth_headers, reviewed, "knew")

    def ids(**params: Any) -> list[str]:
        response = client.get(QUESTIONS, headers=auth_headers, params=params)
        return [row["id"] for row in response.json()["data"]]

    assert ids(due=True) == [pending]
    assert ids(due=False) == [reviewed]
    assert ids(skill_id=skill_id) == [reviewed]
    assert ids(q="STATELESS") == [pending]
    assert ids(q="%") == [pending]  # literal, not a wildcard
    assert ids() == [pending, reviewed]  # soonest due first
    assert ids(sort="-due_on") == [reviewed, pending]


def test_update_and_delete(client: TestClient, auth_headers: dict[str, str]) -> None:
    question_id = _create(client, auth_headers, answer=ANSWER)["id"]
    url = f"{QUESTIONS}/{question_id}"

    updated = client.patch(url, headers=auth_headers, json={"answer": None}).json()["data"]
    assert (updated["question"], updated["answer"]) == (TEXT, None)
    assert client.patch(url, headers=auth_headers, json={"question": None}).status_code == 422

    assert client.delete(url, headers=auth_headers).status_code == 200
    assert client.get(url, headers=auth_headers).status_code == 404


@pytest.mark.parametrize("link", ["skill_id", "interview_id"])
def test_an_unknown_link_is_not_found(
    client: TestClient, auth_headers: dict[str, str], link: str
) -> None:
    response = client.post(QUESTIONS, headers=auth_headers, json={"question": TEXT, link: "x"})

    assert response.status_code == 404


def test_deleting_an_interview_keeps_its_questions(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    application = client.post(
        "/api/v1/applications",
        headers=auth_headers,
        json={"company_name": "Acme", "role": "Engineer", "status": "applied"},
    ).json()["data"]
    interview = client.post(
        "/api/v1/interviews",
        headers=auth_headers,
        json={"application_id": application["id"], "round": 1, "interview_type": "technical"},
    ).json()["data"]
    question_id = _create(client, auth_headers, interview_id=interview["id"])["id"]

    # Interviews are only removed with their application.
    client.delete(f"/api/v1/applications/{application['id']}", headers=auth_headers)

    stored = client.get(f"{QUESTIONS}/{question_id}", headers=auth_headers).json()["data"]
    assert stored["interview_id"] is None


def test_audit_events_never_hold_the_text(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    question_id = _create(client, auth_headers, answer=ANSWER)["id"]
    _review(client, auth_headers, question_id, "forgot")

    events = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_type == "question")
    ).all()

    assert {e.event_type for e in events} == {"question.added", "question.reviewed"}
    recorded = " ".join(f"{e.summary} {e.event_metadata}" for e in events)
    assert TEXT not in recorded and ANSWER not in recorded
