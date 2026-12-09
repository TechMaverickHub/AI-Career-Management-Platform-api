import json
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.migrations import head_revision
from app.core.security import create_access_token
from app.main import create_app
from app.models.audit import AuditEvent
from app.models.auth import User
from app.models.career_profile import CareerProfile
from app.services import auth_service
from tests.conftest import (
    TEST_PASSWORD,
    TEST_USERNAME,
    alembic_config,
    login,
    make_settings,
    sqlite_url,
)

OVERVIEW = "/api/v1/dashboard/overview"
ACTIVITY = "/api/v1/dashboard/activity"
HEALTH = "/api/v1/dashboard/health"
PROFILE = "/api/v1/career-profile"
SECRET_GOALS = "Reach me at jane@example.com or 9876543210"


def _event_types(client: TestClient, headers: dict[str, str]) -> list[str]:
    return [e["event_type"] for e in client.get(ACTIVITY, headers=headers).json()["data"]]


@pytest.mark.parametrize("path", [OVERVIEW, ACTIVITY, HEALTH])
def test_dashboard_routes_require_a_token(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 401


def test_actions_are_recorded_newest_first(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    login(client, password="wrong password!")
    client.put(PROFILE, headers=auth_headers, json={"target_roles": ["AI Engineer"]})
    client.post(f"{PROFILE}/import", headers=auth_headers, json={"target_roles": ["AI Engineer"]})

    assert _event_types(client, auth_headers) == [
        "career_profile.imported",
        "career_profile.updated",
        "auth.login_failed",
        "auth.login",
    ]


def test_profile_events_carry_the_snapshot_version(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    client.put(PROFILE, headers=auth_headers, json={"target_roles": ["AI Engineer"]})
    client.put(PROFILE, headers=auth_headers, json={"target_roles": ["AI Engineer"]})

    events = client.get(ACTIVITY, headers=auth_headers).json()["data"]

    assert events[0]["summary"] == "Career profile updated (no new snapshot)."
    assert events[0]["metadata"] == {"snapshot_version": None, "source": "manual"}
    assert events[1]["summary"] == "Career profile updated (snapshot v1)."
    assert events[1]["entity_type"] == "career_profile"


def test_audit_events_never_hold_secrets_or_personal_data(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    login(client, password="not the password")
    client.put(
        PROFILE,
        headers=auth_headers,
        json={"expected_salary": 3_600_000, "career_goals": SECRET_GOALS},
    )
    client.post(
        "/api/v1/auth/change-password",
        headers=auth_headers,
        json={"current_password": TEST_PASSWORD, "new_password": "a brand new passphrase"},
    )

    stored = [
        json.dumps([e.event_type, e.summary, e.event_metadata])
        for e in db_session.scalars(select(AuditEvent))
    ]
    assert len(stored) == 4
    for forbidden in (
        TEST_PASSWORD,
        "not the password",
        "passphrase",
        "3600000",
        "jane@",
        "9876543210",
        TEST_USERNAME,
    ):
        assert not any(forbidden in event for event in stored), forbidden


def test_rate_limited_logins_are_not_recorded(client: TestClient, user: User) -> None:
    for _ in range(8):
        login(client, password="wrong password!")
    headers = {"Authorization": f"Bearer {_token_for(user)}"}

    assert _event_types(client, headers).count("auth.login_failed") == 5


def _token_for(user: User) -> str:
    return create_access_token(user.id, user.token_version, make_settings()).access_token


def test_activity_is_paginated(client: TestClient, auth_headers: dict[str, str]) -> None:
    for years in (1, 2, 3):
        client.put(PROFILE, headers=auth_headers, json={"experience_years": years})

    page = client.get(ACTIVITY, headers=auth_headers, params={"page": 2, "page_size": 3})

    assert page.json()["meta"] == {"page": 2, "page_size": 3, "total": 4}
    assert [e["event_type"] for e in page.json()["data"]] == ["auth.login"]


def test_overview_without_a_profile_is_empty_and_creates_nothing(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    data = client.get(OVERVIEW, headers=auth_headers).json()["data"]

    assert data["profile"] == {
        "completeness_percent": 0,
        "missing_fields": [
            "target_roles",
            "experience_years",
            "preferred_locations",
            "preferred_company_types",
            "expected_salary",
            "career_goals",
        ],
        "latest_snapshot_version": None,
        "updated_at": None,
    }
    assert db_session.scalars(select(CareerProfile)).first() is None


def test_overview_reports_completeness_snapshot_and_activity(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    body: dict[str, Any] = {
        "target_roles": ["AI Engineer"],
        "experience_years": 6.5,
        "preferred_locations": ["Pune"],
        "current_salary": 2_000_000,  # not part of completeness
    }
    client.put(PROFILE, headers=auth_headers, json=body)

    data = client.get(OVERVIEW, headers=auth_headers).json()["data"]

    assert data["profile"]["completeness_percent"] == 50
    assert data["profile"]["missing_fields"] == [
        "preferred_company_types",
        "expected_salary",
        "career_goals",
    ]
    assert data["profile"]["latest_snapshot_version"] == 1
    assert data["profile"]["updated_at"] is not None
    assert data["activity"]["events_last_7_days"] == 2
    assert data["activity"]["last_login_at"] is not None


def test_health_reports_an_up_to_date_database(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    data = client.get(HEALTH, headers=auth_headers).json()["data"]

    assert data["status"] == "ok"
    assert data["database"] == "ok"
    assert data["migrations"] == {
        "current": head_revision(),
        "head": head_revision(),
        "up_to_date": True,
    }
    assert data["version"] == "0.1.0"


def test_health_is_degraded_when_the_database_is_behind(tmp_path: Path) -> None:
    url = sqlite_url(tmp_path / "behind.db")
    command.upgrade(alembic_config(url), "0003")  # auth exists, the audit table does not
    app = create_app(make_settings(database_url=url))
    with app.state.session_factory() as session:
        user = auth_service.create_user(session, TEST_USERNAME, TEST_PASSWORD)
        token = _token_for(user)

    response = TestClient(app).get(HEALTH, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "degraded"
    assert data["migrations"]["current"] == "0003"
    assert data["migrations"]["up_to_date"] is False
