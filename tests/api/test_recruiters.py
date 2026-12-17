import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.company import Company
from app.models.recruiter import Recruiter, RecruiterInteraction

RECRUITERS = "/api/v1/recruiters"
NAME = "Priya Sharma"
EMAIL = "priya.sharma@talent.example.com"
PHONE = "+91 98765 43210"
PRIVATE_NOTE = "Prefers WhatsApp; budget up to 45 LPA"
PRIVATE_MESSAGE = "Discussed the 45 LPA band and a Bengaluru onsite."


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _create(client: TestClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    response = client.post(RECRUITERS, headers=headers, json={"name": NAME} | body)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _interact(
    client: TestClient, headers: dict[str, str], recruiter_id: str, **body: Any
) -> dict[str, Any]:
    response = client.post(
        f"{RECRUITERS}/{recruiter_id}/interactions",
        headers=headers,
        json={"interaction_type": "call"} | body,
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", RECRUITERS),
        ("post", RECRUITERS),
        ("patch", f"{RECRUITERS}/x"),
        ("post", f"{RECRUITERS}/x/interactions"),
        ("get", f"{RECRUITERS}/x/interactions"),
    ],
)
def test_recruiter_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json={}).status_code == 401


def test_create_keeps_contact_details_and_shares_the_company(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    client.post(
        "/api/v1/jobs/import",
        headers=auth_headers,
        json={"title": "AI Engineer", "company_name": "Acme Corp", "description": "RAG."},
    )

    created = _create(
        client,
        auth_headers,
        company_name="ACME  corp",
        email=EMAIL,
        phone=PHONE,
        notes=PRIVATE_NOTE,
    )

    assert created["name"] == NAME
    assert (created["email"], created["phone"], created["notes"]) == (EMAIL, PHONE, PRIVATE_NOTE)
    assert created["company"]["name"] == "Acme Corp"
    assert created["last_contacted_at"] is None
    assert len(db_session.scalars(select(Company)).all()) == 1


def test_create_without_a_company(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert _create(client, auth_headers)["company"] is None


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"name": "  "}, "body.name"),
        ({"email": "priya.sharma"}, "body.email"),
        ({"email": "priya@example"}, "body.email"),
        ({"email": "priya @example.com"}, "body.email"),
        ({"phone": "12345"}, "body.phone"),
        ({"phone": "+91 98765 43210 1234"}, "body.phone"),  # 16 digits
        ({"phone": "call me maybe"}, "body.phone"),
        ({"notes": "x" * 5001}, "body.notes"),
        ({"linkedin": "x"}, "body.linkedin"),
    ],
    ids=[
        "blank-name",
        "email-no-at",
        "email-no-tld",
        "email-space",
        "phone-too-short",
        "phone-too-long",
        "phone-letters",
        "notes-too-long",
        "unknown-field",
    ],
)
def test_invalid_recruiters_are_rejected_without_echoing_input(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    response = client.post(RECRUITERS, headers=auth_headers, json={"name": NAME} | body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field
    # Values long enough to recognise must not come back (a 1-letter one appears anyway).
    for value in body.values():
        if len(str(value).strip()) >= 5:
            assert str(value) not in response.text


@pytest.mark.parametrize(
    "phone", ["9876543210", "+91-98765-43210", "(080) 4123 4567", "+1 415.555.0100"]
)
def test_common_phone_formats_are_accepted(
    client: TestClient, auth_headers: dict[str, str], phone: str
) -> None:
    assert _create(client, auth_headers, phone=phone)["phone"] == phone


def test_patch_changes_only_the_fields_sent(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    created = _create(client, auth_headers, company_name="Acme", email=EMAIL, phone=PHONE)

    response = client.patch(
        f"{RECRUITERS}/{created['id']}",
        headers=auth_headers,
        json={"phone": None, "company_name": None, "notes": "Met at a meetup"},
    )

    assert response.status_code == 200
    updated = response.json()["data"]
    assert (updated["name"], updated["email"]) == (NAME, EMAIL)
    assert (updated["phone"], updated["company"]) == (None, None)
    assert updated["notes"] == "Met at a meetup"


def test_patch_can_move_a_recruiter_to_another_company(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    created = _create(client, auth_headers, company_name="Acme")

    response = client.patch(
        f"{RECRUITERS}/{created['id']}", headers=auth_headers, json={"company_name": "Globex"}
    )

    assert response.json()["data"]["company"]["name"] == "Globex"


@pytest.mark.parametrize(
    ("body", "status_code"),
    [({"name": None}, 422), ({"email": "bad"}, 422), ({"id": "other"}, 422)],
    ids=["null-name", "bad-email", "unknown-field"],
)
def test_invalid_patches_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], status_code: int
) -> None:
    created = _create(client, auth_headers)

    response = client.patch(f"{RECRUITERS}/{created['id']}", headers=auth_headers, json=body)

    assert response.status_code == status_code


def test_unknown_recruiter_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    for method, path, body in [
        ("patch", f"{RECRUITERS}/nope", {"notes": "x"}),
        ("post", f"{RECRUITERS}/nope/interactions", {"interaction_type": "call"}),
        ("get", f"{RECRUITERS}/nope/interactions", None),
    ]:
        response = client.request(method, path, headers=auth_headers, json=body)
        assert response.status_code == 404
        assert response.json()["error"]["message"] == "Recruiter not found."


def test_interaction_defaults_to_now_and_updates_last_contacted(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    recruiter = _create(client, auth_headers)
    before = datetime.now(UTC)

    interaction = _interact(
        client, auth_headers, recruiter["id"], message=PRIVATE_MESSAGE, next_follow_up="2026-12-20"
    )

    logged_at = datetime.fromisoformat(interaction["interaction_date"])
    assert before - timedelta(seconds=1) <= logged_at <= datetime.now(UTC)
    assert interaction["message"] == PRIVATE_MESSAGE
    assert interaction["next_follow_up"] == "2026-12-20"
    listed = client.get(RECRUITERS, headers=auth_headers).json()["data"][0]
    assert listed["last_contacted_at"] == interaction["interaction_date"]


def test_back_filled_history_never_moves_last_contacted_backwards(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    recruiter = _create(client, auth_headers)
    recent = _iso(datetime.now(UTC) - timedelta(days=1))
    _interact(client, auth_headers, recruiter["id"], interaction_date=recent)

    _interact(client, auth_headers, recruiter["id"], interaction_date="2026-01-05T10:00:00+05:30")

    listed = client.get(RECRUITERS, headers=auth_headers).json()["data"][0]
    assert listed["last_contacted_at"] == recent


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"interaction_type": "sms"}, "body.interaction_type"),
        ({"interaction_type": "call", "message": ""}, "body.message"),
        ({"interaction_type": "call", "message": "x" * 10_001}, "body.message"),
        (
            {"interaction_type": "call", "interaction_date": "2026-01-05T10:00:00"},
            "body.interaction_date",
        ),
        ({"interaction_type": "call", "recruiter_id": "x"}, "body.recruiter_id"),
    ],
    ids=["unknown-type", "empty-message", "message-too-long", "naive-date", "unknown-field"],
)
def test_invalid_interactions_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    recruiter = _create(client, auth_headers)

    response = client.post(
        f"{RECRUITERS}/{recruiter['id']}/interactions", headers=auth_headers, json=body
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


def test_future_interactions_are_rejected_but_small_clock_skew_is_not(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    recruiter = _create(client, auth_headers)
    url = f"{RECRUITERS}/{recruiter['id']}/interactions"

    skewed = client.post(
        url,
        headers=auth_headers,
        json={
            "interaction_type": "email",
            "interaction_date": _iso(datetime.now(UTC) + timedelta(minutes=2)),
        },
    )
    future = client.post(
        url,
        headers=auth_headers,
        json={
            "interaction_type": "email",
            "interaction_date": _iso(datetime.now(UTC) + timedelta(hours=1)),
        },
    )

    assert skewed.status_code == 201
    assert future.status_code == 422
    assert future.json()["error"]["details"][0]["field"] == "body.interaction_date"


def test_interaction_history_is_newest_first_and_paginated(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    recruiter = _create(client, auth_headers)
    other = _create(client, auth_headers, name="Someone Else")
    for days_ago, kind in [(3, "email"), (1, "call"), (2, "meeting")]:
        moment = _iso(datetime.now(UTC) - timedelta(days=days_ago))
        _interact(
            client, auth_headers, recruiter["id"], interaction_type=kind, interaction_date=moment
        )
    _interact(client, auth_headers, other["id"])

    first = client.get(
        f"{RECRUITERS}/{recruiter['id']}/interactions",
        headers=auth_headers,
        params={"page_size": 2},
    ).json()
    second = client.get(
        f"{RECRUITERS}/{recruiter['id']}/interactions",
        headers=auth_headers,
        params={"page": 2, "page_size": 2},
    ).json()

    assert [i["interaction_type"] for i in first["data"]] == ["call", "meeting"]
    assert [i["interaction_type"] for i in second["data"]] == ["email"]
    assert first["meta"] == {"page": 1, "page_size": 2, "total": 3}


def test_deleting_a_recruiter_cascades_to_interactions(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    recruiter = _create(client, auth_headers)
    _interact(client, auth_headers, recruiter["id"])

    db_session.delete(db_session.get(Recruiter, recruiter["id"]))
    db_session.commit()

    assert db_session.scalars(select(RecruiterInteraction)).all() == []


@pytest.fixture
def three_recruiters(client: TestClient, auth_headers: dict[str, str]) -> None:
    anil = _create(client, auth_headers, name="anil kumar", company_name="Globex")
    bela = _create(client, auth_headers, name="Bela 100%_Hire", company_name="Acme Corp")
    _create(client, auth_headers, name="Chitra Rao")  # never contacted, no company
    _interact(
        client,
        auth_headers,
        anil["id"],
        interaction_date=_iso(datetime.now(UTC) - timedelta(days=5)),
    )
    _interact(
        client,
        auth_headers,
        bela["id"],
        interaction_date=_iso(datetime.now(UTC) - timedelta(days=1)),
    )


@pytest.mark.usefixtures("three_recruiters")
@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, ["Bela 100%_Hire", "anil kumar", "Chitra Rao"]),
        ({"sort": "last_contacted_at"}, ["anil kumar", "Bela 100%_Hire", "Chitra Rao"]),
        ({"sort": "name"}, ["anil kumar", "Bela 100%_Hire", "Chitra Rao"]),
        ({"sort": "-name"}, ["Chitra Rao", "Bela 100%_Hire", "anil kumar"]),
        ({"q": "RAO"}, ["Chitra Rao"]),
        ({"q": "%"}, ["Bela 100%_Hire"]),
        ({"q": "_"}, ["Bela 100%_Hire"]),
        ({"company": "acme"}, ["Bela 100%_Hire"]),
        ({"company": "nobody"}, []),
    ],
)
def test_list_filters_and_sorts(
    client: TestClient, auth_headers: dict[str, str], params: dict[str, Any], expected: list[str]
) -> None:
    response = client.get(RECRUITERS, headers=auth_headers, params=params)

    assert response.status_code == 200, response.text
    assert [r["name"] for r in response.json()["data"]] == expected


@pytest.mark.usefixtures("three_recruiters")
def test_list_is_paginated_and_rejects_bad_parameters(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    page = client.get(RECRUITERS, headers=auth_headers, params={"page": 2, "page_size": 2})

    assert page.json()["meta"] == {"page": 2, "page_size": 2, "total": 3}
    assert [r["name"] for r in page.json()["data"]] == ["Chitra Rao"]
    for bad in ({"sort": "email"}, {"page_size": 0}, {"q": "x" * 201}):
        assert client.get(RECRUITERS, headers=auth_headers, params=bad).status_code == 422


def test_audit_events_never_contain_recruiter_data(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    recruiter = _create(
        client, auth_headers, company_name="Acme", email=EMAIL, phone=PHONE, notes=PRIVATE_NOTE
    )
    client.patch(f"{RECRUITERS}/{recruiter['id']}", headers=auth_headers, json={"email": None})
    _interact(
        client, auth_headers, recruiter["id"], interaction_type="email", message=PRIVATE_MESSAGE
    )

    events = [
        e
        for e in db_session.scalars(select(AuditEvent).order_by(AuditEvent.created_at))
        if e.event_type.startswith("recruiter.")
    ]

    assert [e.event_type for e in events] == [
        "recruiter.created",
        "recruiter.updated",
        "recruiter.interaction_added",
    ]
    assert events[1].event_metadata == {"fields": ["email"]}
    assert events[2].event_metadata == {"interaction_type": "email"}
    stored = json.dumps([[e.summary, e.event_metadata] for e in events])
    for private in ("Priya", "Sharma", "talent.example", "98765", "45 LPA", "WhatsApp"):
        assert private not in stored
