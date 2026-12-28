"""One approved update, from the queue to verified. Every step is reported to the API, so a
run that stops half way is picked up by the next one."""

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from helper.api import ApiClient, ApiError

UPDATES = "profile-optimizer/updates"
# Furthest along first: finish what was started before claiming anything new.
UNFINISHED = ("user_saved", "ready_for_review", "local_revalidation")
Item = dict[str, Any]


class Browser(Protocol):
    def open_profile(self) -> None: ...
    def signed_out(self) -> bool: ...
    def challenge(self) -> str | None: ...
    def fill_headline(self, text: str) -> bool: ...
    def shows(self, fragments: list[str]) -> bool: ...
    def screenshot(self, path: Path) -> None: ...


class Console(Protocol):
    def ask(self, prompt: str) -> str: ...
    def say(self, message: str) -> None: ...


def run(api: ApiClient, browser: Browser, console: Console, screenshots: Path) -> str | None:
    """Handle one update and return its final status, or None when there is nothing to do."""
    item = _unfinished(api) or api.get(f"{UPDATES}/next")
    if item is None:
        console.say("No approved update is waiting.")
        return None
    _open_signed_in(browser, console)  # before claiming, so a login problem changes nothing
    if item["status"] == "queued":
        item = api.post(f"{UPDATES}/{item['id']}/start")
    if item["status"] in ("local_revalidation", "ready_for_review"):
        item = _fill_and_wait_for_save(api, browser, console, item)
    if item["status"] == "user_saved":
        item = _verify(api, browser, console, item, screenshots)
    console.say(f"Update is now: {item['status']}. {item.get('failure_reason') or ''}".strip())
    return item["status"]


def _open_signed_in(browser: Browser, console: Console) -> None:
    browser.open_profile()
    while browser.signed_out():
        console.ask("Sign in to Naukri in the browser window, then press Enter. ")
        browser.open_profile()


def _unfinished(api: ApiClient) -> Item | None:
    for status in UNFINISHED:
        if items := api.get(UPDATES, status=status):
            return items[0]
    return None


def _fill_and_wait_for_save(api: ApiClient, browser: Browser, console: Console, item: Item) -> Item:
    path = f"{UPDATES}/{item['id']}"
    if kind := browser.challenge():
        return api.post(f"{path}/challenge", {"kind": kind})
    _fill(browser, console, item)
    if item["status"] == "local_revalidation":
        item = api.post(f"{path}/filled")
    answer = console.ask("Check the text, click Save on Naukri, then type 'saved'. ")
    if answer.strip().lower() != "saved":
        console.say("Not reported as saved. Run the helper again when you are ready.")
        return item
    try:
        return api.post(f"{path}/saved")
    except ApiError as exc:
        if exc.status != 409:  # 409: already confirmed or cancelled in the dashboard
            raise
        return api.get(path)


def _fill(browser: Browser, console: Console, item: Item) -> None:
    content = item["approved_content"]
    if item["section"] == "headline":
        console.say("Click the pencil next to 'Resume headline'. The helper will type the text.")
        if browser.fill_headline(content):
            return
    console.say(f"Enter this yourself:\n\n{content}\n")
    console.ask("When it is in the form (not saved yet), press Enter. ")


def _verify(
    api: ApiClient, browser: Browser, console: Console, item: Item, screenshots: Path
) -> Item:
    path = f"{UPDATES}/{item['id']}"
    _open_signed_in(browser, console)  # reload: compare what Naukri kept, not what was typed
    if kind := browser.challenge():
        return api.post(f"{path}/challenge", {"kind": kind})
    content = item["approved_content"]
    fragments = content.split(", ") if item["section"] == "key_skills" else [content]
    matched = browser.shows(fragments)
    screenshots.mkdir(parents=True, exist_ok=True)
    shot = screenshots / f"{item['id']}.png"
    browser.screenshot(shot)
    return api.post(
        f"{path}/verification",
        {
            "screenshot_sha256": hashlib.sha256(shot.read_bytes()).hexdigest(),
            "screenshot_ref": shot.name,  # the image itself stays on this machine
            "content_matched": matched,
            "captured_at": datetime.now(UTC).isoformat(),
        },
    )
