from datetime import UTC

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.auth import User
from app.services.auth_service import LOGIN_MAX_FAILURES
from tests.conftest import TEST_PASSWORD, TEST_USERNAME, login

ME = "/api/v1/auth/me"
LOGOUT = "/api/v1/auth/logout"
CHANGE_PASSWORD = "/api/v1/auth/change-password"
NEW_PASSWORD = "a brand new passphrase"


def _bearer(response) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


def test_login_returns_a_bearer_token(client: TestClient, user: User) -> None:
    response = login(client)

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["token_type"] == "bearer"
    assert data["expires_in"] == 3600
    assert data["access_token"]


def test_login_is_case_insensitive_on_the_username(client: TestClient, user: User) -> None:
    assert login(client, username=TEST_USERNAME.upper()).status_code == 200


@pytest.mark.parametrize(
    ("username", "password"),
    [(TEST_USERNAME, "wrong password!"), ("nobody", TEST_PASSWORD)],
    ids=["wrong-password", "unknown-user"],
)
def test_bad_credentials_get_one_indistinguishable_401(
    client: TestClient, user: User, username: str, password: str
) -> None:
    response = login(client, username=username, password=password)

    assert response.status_code == 401
    assert response.json()["error"] == {
        "code": "INVALID_CREDENTIALS",
        "message": "Invalid username or password.",
        "details": [],
    }


def test_repeated_failures_are_rate_limited_until_the_window_passes(
    client: TestClient, user: User
) -> None:
    for _ in range(LOGIN_MAX_FAILURES):
        assert login(client, password="wrong password!").status_code == 401

    response = login(client)  # even the right password is refused while limited

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"
    assert 1 <= int(response.headers["retry-after"]) <= 300


def test_me_returns_the_user_without_secrets(
    client: TestClient, user: User, auth_headers: dict[str, str]
) -> None:
    response = client.get(ME, headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["data"] == {"id": user.id, "username": TEST_USERNAME}


@pytest.mark.parametrize(
    "headers",
    [{}, {"Authorization": "Bearer not-a-jwt"}, {"Authorization": "Basic b3duZXI6eA=="}],
    ids=["missing", "garbage", "wrong-scheme"],
)
def test_protected_routes_reject_bad_tokens_with_401(
    client: TestClient, user: User, headers: dict[str, str]
) -> None:
    response = client.get(ME, headers=headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "NOT_AUTHENTICATED"
    assert response.headers["www-authenticate"] == "Bearer"


def test_logout_revokes_only_that_token(client: TestClient, user: User) -> None:
    first, second = _bearer(login(client)), _bearer(login(client))

    assert client.post(LOGOUT, headers=first).status_code == 200

    assert client.get(ME, headers=first).status_code == 401
    assert client.get(ME, headers=second).status_code == 200


def test_change_password_revokes_every_token_and_the_new_password_works(
    client: TestClient, user: User
) -> None:
    current, other_device = _bearer(login(client)), _bearer(login(client))

    response = client.post(
        CHANGE_PASSWORD,
        headers=current,
        json={"current_password": TEST_PASSWORD, "new_password": NEW_PASSWORD},
    )

    assert response.status_code == 200
    assert client.get(ME, headers=current).status_code == 401
    assert client.get(ME, headers=other_device).status_code == 401
    assert login(client).status_code == 401
    assert login(client, password=NEW_PASSWORD).status_code == 200


@pytest.mark.parametrize(
    ("current_password", "new_password", "field"),
    [
        ("not my password", NEW_PASSWORD, "body.current_password"),
        (TEST_PASSWORD, TEST_PASSWORD, "body.new_password"),
        (TEST_PASSWORD, "short", "body.new_password"),
    ],
    ids=["wrong-current", "unchanged", "too-short"],
)
def test_change_password_rejects_bad_input_with_422_and_keeps_the_session(
    client: TestClient,
    auth_headers: dict[str, str],
    current_password: str,
    new_password: str,
    field: str,
) -> None:
    response = client.post(
        CHANGE_PASSWORD,
        headers=auth_headers,
        json={"current_password": current_password, "new_password": new_password},
    )

    assert response.status_code == 422
    assert [d["field"] for d in response.json()["error"]["details"]] == [field]
    assert current_password not in response.text
    assert client.get(ME, headers=auth_headers).status_code == 200


def test_user_timestamps_are_aware_utc(db_session: Session, user: User) -> None:
    db_session.expire_all()
    stored = db_session.get(User, user.id)

    assert stored is not None
    assert stored.created_at.tzinfo is UTC
    assert stored.updated_at.tzinfo is UTC
