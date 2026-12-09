from typing import Any

import pytest
from fastapi.testclient import TestClient

PROFILE = "/api/v1/career-profile"
IMPORT = "/api/v1/career-profile/import"
SNAPSHOTS = "/api/v1/career-profile/snapshots"

FULL_PROFILE: dict[str, Any] = {
    "target_roles": ["AI Engineer", "ML Engineer"],
    "experience_years": 6.5,
    "preferred_locations": ["Bengaluru", "Remote"],
    "preferred_company_types": ["Product"],
    "current_salary": 2_400_000,
    "expected_salary": 3_600_000,
    "career_goals": "Lead an applied AI team. Reach me at jane@example.com or 9876543210.",
}


def _snapshots(client: TestClient, headers: dict[str, str], **params: int) -> dict[str, Any]:
    response = client.get(SNAPSHOTS, headers=headers, params=params)
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", PROFILE), ("PUT", PROFILE), ("POST", IMPORT), ("GET", SNAPSHOTS)],
)
def test_every_route_requires_a_token(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, json=FULL_PROFILE)

    assert response.status_code == 401


def test_first_read_returns_an_empty_profile(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    first = client.get(PROFILE, headers=auth_headers).json()["data"]
    second = client.get(PROFILE, headers=auth_headers).json()["data"]

    assert first["id"] == second["id"]
    assert first["target_roles"] == []
    assert first["experience_years"] is None
    assert first["career_goals"] is None


def test_put_replaces_the_profile_and_records_snapshot_version_1(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.put(PROFILE, headers=auth_headers, json=FULL_PROFILE)

    assert response.status_code == 200
    body = response.json()
    assert body["meta"] == {"snapshot_version": 1}
    data = body["data"]
    assert {key: data[key] for key in FULL_PROFILE} == FULL_PROFILE
    assert client.get(PROFILE, headers=auth_headers).json()["data"] == data


def test_put_is_a_full_replacement(client: TestClient, auth_headers: dict[str, str]) -> None:
    client.put(PROFILE, headers=auth_headers, json=FULL_PROFILE)

    data = client.put(
        PROFILE, headers=auth_headers, json={"target_roles": ["Data Engineer"]}
    ).json()["data"]

    assert data["target_roles"] == ["Data Engineer"]
    assert data["expected_salary"] is None
    assert data["preferred_locations"] == []


def test_snapshots_hold_sanitized_content_without_salaries(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    client.put(PROFILE, headers=auth_headers, json=FULL_PROFILE)

    snapshot = _snapshots(client, auth_headers)["data"][0]

    content = snapshot["sanitized_content"]
    assert snapshot["source"] == "manual"
    assert "current_salary" not in content
    assert "expected_salary" not in content
    assert content["career_goals"] == "Lead an applied AI team. Reach me at [email] or [phone]."
    assert content["target_roles"] == FULL_PROFILE["target_roles"]


def test_profile_keeps_the_original_goals_text(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    data = client.put(PROFILE, headers=auth_headers, json=FULL_PROFILE).json()["data"]

    assert data["career_goals"] == FULL_PROFILE["career_goals"]


def test_no_new_snapshot_when_snapshot_content_is_unchanged(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    client.put(PROFILE, headers=auth_headers, json=FULL_PROFILE)
    same = client.put(PROFILE, headers=auth_headers, json=FULL_PROFILE)
    salary_only = client.put(
        PROFILE, headers=auth_headers, json={**FULL_PROFILE, "expected_salary": 4_000_000}
    )

    assert same.json()["meta"] == {"snapshot_version": None}
    assert salary_only.json()["meta"] == {"snapshot_version": None}
    assert salary_only.json()["data"]["expected_salary"] == 4_000_000
    assert _snapshots(client, auth_headers)["meta"]["total"] == 1


def test_import_records_its_source(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.post(IMPORT, headers=auth_headers, json=FULL_PROFILE)

    assert response.status_code == 200
    assert response.json()["meta"] == {"snapshot_version": 1}
    assert _snapshots(client, auth_headers)["data"][0]["source"] == "import"


def test_lists_are_trimmed_and_deduplicated_ignoring_case(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    body = {"preferred_locations": [" Bengaluru ", "bengaluru", "Pune", "PUNE "]}

    data = client.put(PROFILE, headers=auth_headers, json=body).json()["data"]

    assert data["preferred_locations"] == ["Bengaluru", "Pune"]


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"unknown": 1}, "body.unknown"),
        ({"experience_years": 61}, "body.experience_years"),
        ({"experience_years": 6.25}, "body.experience_years"),
        ({"expected_salary": -1}, "body.expected_salary"),
        ({"target_roles": ["  "]}, "body.target_roles"),
        ({"target_roles": [f"Role {i}" for i in range(21)]}, "body.target_roles"),
        ({"career_goals": "x" * 2001}, "body.career_goals"),
    ],
    ids=[
        "unknown-field",
        "too-experienced",
        "two-decimals",
        "negative-salary",
        "blank-item",
        "too-many-items",
        "goals-too-long",
    ],
)
def test_invalid_profiles_are_rejected(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any], field: str
) -> None:
    response = client.put(PROFILE, headers=auth_headers, json=body)

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"].startswith(field)


def test_snapshots_are_paginated_newest_first(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    for years in (1, 2, 3):
        client.put(PROFILE, headers=auth_headers, json={"experience_years": years})

    first_page = _snapshots(client, auth_headers, page=1, page_size=2)
    last_page = _snapshots(client, auth_headers, page=2, page_size=2)
    beyond = _snapshots(client, auth_headers, page=3, page_size=2)

    assert [s["profile_version"] for s in first_page["data"]] == [3, 2]
    assert first_page["meta"] == {"page": 1, "page_size": 2, "total": 3}
    assert [s["profile_version"] for s in last_page["data"]] == [1]
    assert beyond["data"] == []
    assert beyond["meta"]["total"] == 3


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": 101}])
def test_pagination_limits_are_enforced(
    client: TestClient, auth_headers: dict[str, str], params: dict[str, int]
) -> None:
    response = client.get(SNAPSHOTS, headers=auth_headers, params=params)

    assert response.status_code == 422
