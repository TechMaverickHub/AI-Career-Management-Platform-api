"""The helper's state flow against the real API, with a fake browser and a scripted user."""

import hashlib
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.models.auth import User
from helper.api import ApiClient, ApiError
from helper.flow import run
from tests.api.test_naukri_updates import UPDATES, _queued
from tests.conftest import TEST_PASSWORD, TEST_USERNAME


class FakeBrowser:
    def __init__(self, *, fills: bool = True, shows: bool = True, challenge: str | None = None):
        self.fills, self._shows, self._challenge = fills, shows, challenge
        self.filled: list[str] = []
        self.opened = 0

    def open_profile(self) -> None:
        self.opened += 1

    def signed_out(self) -> bool:
        return False

    def challenge(self) -> str | None:
        return self._challenge

    def fill_headline(self, text: str) -> bool:
        if self.fills:
            self.filled.append(text)
        return self.fills

    def shows(self, fragments: list[str]) -> bool:
        return self._shows

    def screenshot(self, path: Path) -> None:
        path.write_bytes(b"png")


class Console:
    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.said: list[str] = []

    def ask(self, prompt: str) -> str:
        self.said.append(prompt)
        return self.answers.pop(0)

    def say(self, message: str) -> None:
        self.said.append(message)


@pytest.fixture
def api(client: TestClient, user: User) -> ApiClient:
    return ApiClient(client, TEST_USERNAME, TEST_PASSWORD)


def _item(api: ApiClient, update_id: str) -> dict:
    return api.get(f"profile-optimizer/updates/{update_id}")


def test_fills_waits_for_the_users_save_and_verifies(
    api: ApiClient, client: TestClient, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    update_id = _queued(client, auth_headers)
    browser = FakeBrowser()

    status = run(api, browser, Console("saved"), tmp_path)

    item = _item(api, update_id)
    assert status == item["status"] == "verified"
    assert browser.filled == [item["approved_content"]]
    [record] = item["verifications"]
    assert record["screenshot_sha256"] == hashlib.sha256(b"png").hexdigest()
    assert record["screenshot_ref"] == f"{update_id}.png"


def test_without_the_users_save_nothing_is_reported_saved_and_the_next_run_resumes(
    api: ApiClient, client: TestClient, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    update_id = _queued(client, auth_headers)

    first = run(api, FakeBrowser(), Console(""), tmp_path)
    second = run(api, FakeBrowser(), Console("saved"), tmp_path)

    assert (first, second) == ("ready_for_review", "verified")
    assert _item(api, update_id)["status"] == "verified"


def test_a_save_confirmed_in_the_dashboard_is_not_an_error(
    api: ApiClient, client: TestClient, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    update_id = _queued(client, auth_headers)

    class DashboardFirst(Console):
        def ask(self, prompt: str) -> str:
            client.post(f"{UPDATES}/{update_id}/saved", headers=auth_headers)
            return super().ask(prompt)

    assert run(api, FakeBrowser(), DashboardFirst("saved"), tmp_path) == "verified"


def test_when_the_field_is_not_found_the_user_gets_the_text_to_paste(
    api: ApiClient, client: TestClient, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    update_id = _queued(client, auth_headers)
    console = Console("", "saved")

    status = run(api, FakeBrowser(fills=False), console, tmp_path)

    assert status == "verified"
    assert any(_item(api, update_id)["approved_content"] in line for line in console.said)


def test_a_mismatch_after_save_is_recorded_as_failed(
    api: ApiClient, client: TestClient, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    _queued(client, auth_headers)

    assert run(api, FakeBrowser(shows=False), Console("saved"), tmp_path) == "failed"


def test_a_captcha_stops_without_filling(
    api: ApiClient, client: TestClient, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    _queued(client, auth_headers)
    browser = FakeBrowser(challenge="captcha")

    assert run(api, browser, Console(), tmp_path) == "manual_action_required"
    assert browser.filled == []


def test_with_nothing_queued_the_browser_is_not_opened(api: ApiClient, tmp_path: Path) -> None:
    browser = FakeBrowser()

    assert run(api, browser, Console(), tmp_path) is None
    assert browser.opened == 0


def test_a_wrong_password_is_reported(client: TestClient, user: User) -> None:
    with pytest.raises(ApiError, match="401"):
        ApiClient(client, TEST_USERNAME, "wrong-password").get("profile-optimizer/updates/next")


def test_an_expired_naukri_session_asks_for_sign_in_before_verifying(
    api: ApiClient, client: TestClient, auth_headers: dict[str, str], tmp_path: Path
) -> None:
    _queued(client, auth_headers)

    class Expiring(FakeBrowser):
        def signed_out(self) -> bool:
            return self.opened == 2  # the reload for verification lands on the login page

    console = Console("saved", "")

    assert run(api, Expiring(), console, tmp_path) == "verified"
    assert any("Sign in" in line for line in console.said)
