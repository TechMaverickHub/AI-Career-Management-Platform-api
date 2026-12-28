"""`uv run --group helper python -m helper --api-url https://...`: handle one update."""

import argparse
import getpass
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx
from playwright.sync_api import Error as PlaywrightError

from helper.api import ApiClient, ApiError
from helper.flow import run
from helper.naukri import NaukriPage

PROFILE_URL = "https://www.naukri.com/mnjuser/profile"


class _Terminal:
    def ask(self, prompt: str) -> str:
        return input(prompt)

    def say(self, message: str) -> None:
        print(message)


def _api_url(value: str) -> str:
    parsed = urlparse(value)
    if parsed.scheme == "https" or parsed.hostname in ("localhost", "127.0.0.1"):
        return value
    raise argparse.ArgumentTypeError("use https: your password is sent to this address")


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m helper", description=__doc__)
    parser.add_argument(
        "--api-url",
        type=_api_url,
        default=os.environ.get("HELPER_API_URL", "http://127.0.0.1:8000"),
    )
    parser.add_argument("--username", default=os.environ.get("HELPER_USERNAME"))
    parser.add_argument("--profile-url", default=PROFILE_URL)
    return parser.parse_args()


def main() -> int:
    args = _arguments()
    username = args.username or input("API username: ")
    password = getpass.getpass("API password: ")
    home = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "career-naukri-helper"
    try:
        # A long timeout: a sleeping free-tier host takes about a minute to wake.
        with httpx.Client(base_url=args.api_url, timeout=90) as http:
            api = ApiClient(http, username, password)
            with NaukriPage(home / "browser", args.profile_url) as page:
                run(api, page, _Terminal(), home / "screenshots")
    except (ApiError, httpx.HTTPError, PlaywrightError) as exc:
        print(f"Stopped: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Stopped. Run the helper again to continue.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
