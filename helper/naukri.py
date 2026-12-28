"""The Naukri profile page in the user's installed Edge. Reads and types; never clicks.

The headline selectors are unverified against the live site: when none matches, the flow
asks the user to paste the text instead.
"""

from pathlib import Path

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

HEADLINE_FIELD = ", ".join(
    (
        'textarea[placeholder*="Resume Headline" i]',
        'input[placeholder*="Resume Headline" i]',
        'textarea[name*="headline" i]',
        'input[name*="headline" i]',
    )
)
_CHALLENGES = {
    "captcha": ("captcha", "verify you are human"),
    "otp": ("enter otp", "enter the otp"),
}


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


class NaukriPage:
    """Use as a context manager. The browser profile keeps the user signed in between runs."""

    def __init__(
        self, user_data: Path, url: str, *, headless: bool = False, wait_seconds: float = 180
    ) -> None:
        self._user_data, self._url, self._headless = user_data, url, headless
        self._wait_ms = wait_seconds * 1000

    def __enter__(self) -> "NaukriPage":
        self._playwright = sync_playwright().start()
        self._context = self._playwright.chromium.launch_persistent_context(
            str(self._user_data), channel="msedge", headless=self._headless
        )
        self.page = self._context.pages[0] if self._context.pages else self._context.new_page()
        return self

    def __exit__(self, *_: object) -> None:
        self._context.close()
        self._playwright.stop()

    def open_profile(self) -> None:
        self.page.goto(self._url, wait_until="domcontentloaded", timeout=60_000)

    def signed_out(self) -> bool:
        return "login" in self.page.url.lower()

    def challenge(self) -> str | None:
        text = _plain(self.page.inner_text("body"))
        return next((k for k, marks in _CHALLENGES.items() if any(m in text for m in marks)), None)

    def fill_headline(self, text: str) -> bool:
        field = self.page.locator(HEADLINE_FIELD).first
        try:
            field.wait_for(state="visible", timeout=self._wait_ms)
        except PlaywrightTimeoutError:
            return False
        field.fill(text)
        return True

    def shows(self, fragments: list[str]) -> bool:
        """Whether the page's visible text comes to contain every fragment."""
        wanted = [_plain(fragment) for fragment in fragments]
        for _ in range(15):  # the profile renders after the document loads
            text = _plain(self.page.inner_text("body"))
            if all(fragment in text for fragment in wanted):
                return True
            self.page.wait_for_timeout(1000)
        return False

    def screenshot(self, path: Path) -> None:
        self.page.screenshot(path=str(path), full_page=True)
