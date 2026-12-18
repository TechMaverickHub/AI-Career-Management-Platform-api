"""GitHub REST API, repository contents (https://docs.github.com/en/rest/repos/contents).

`GET /repos/{repo}/contents/{path}?ref=` reads a file (sha + base64 content; 404 if missing);
`PUT` creates or replaces it (`sha` required to replace; a stale sha is refused with 409).
The token travels in the Authorization header only, never in a URL or an error message.
"""

import base64
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import httpx

from app.core.config import Settings
from app.integrations.github.credentials import read_generic_credential

API_URL = "https://api.github.com"
API_VERSION = "2022-11-28"
TIMEOUT_SECONDS = 20.0
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")

ErrorKind = Literal["unauthorized", "not_found", "conflict", "rejected", "unavailable", "malformed"]


class GitHubError(Exception):
    def __init__(self, kind: ErrorKind, message: str) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind


@dataclass(frozen=True)
class RemoteFile:
    sha: str
    content: bytes


class GitHubGateway(Protocol):
    def get_file(self, path: str) -> RemoteFile | None: ...

    def put_file(self, path: str, content: bytes, message: str, sha: str | None) -> str: ...


class GitHubClient:
    def __init__(
        self, repo: str, branch: str, token: str, transport: httpx.BaseTransport | None = None
    ) -> None:
        self._branch = branch
        self._client = httpx.Client(
            base_url=f"{API_URL}/repos/{repo}/contents/",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": API_VERSION,
            },
            timeout=TIMEOUT_SECONDS,
            transport=transport,
            follow_redirects=False,
        )

    def get_file(self, path: str) -> RemoteFile | None:
        """The file on the branch, or None if it does not exist."""
        response = self._request("GET", path, params={"ref": self._branch})
        if response.status_code == 404:
            return None
        body = _json(_checked(response))
        try:
            content = base64.b64decode(body["content"]) if body.get("encoding") == "base64" else b""
            return RemoteFile(sha=str(body["sha"]), content=content)
        except (KeyError, TypeError, ValueError) as exc:
            raise GitHubError("malformed", "GitHub's file reply was not understood.") from exc

    def put_file(self, path: str, content: bytes, message: str, sha: str | None) -> str:
        """Create (sha None) or replace the file; returns the new blob sha."""
        payload: dict[str, Any] = {
            "message": message,
            "content": base64.b64encode(content).decode("ascii"),
            "branch": self._branch,
        }
        if sha is not None:
            payload["sha"] = sha
        body = _json(_checked(self._request("PUT", path, json=payload)))
        try:
            return str(body["content"]["sha"])
        except (KeyError, TypeError) as exc:
            raise GitHubError("malformed", "GitHub's write reply was not understood.") from exc

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            return self._client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise GitHubError("unavailable", "GitHub could not be reached.") from exc


def _checked(response: httpx.Response) -> httpx.Response:
    status = response.status_code
    if status < 400:
        return response
    if status in (401, 403):
        raise GitHubError("unauthorized", f"GitHub refused the token ({status}).")
    if status == 404:
        raise GitHubError("not_found", "The repository or branch was not found.")
    if status == 409:
        raise GitHubError("conflict", "The file changed on GitHub.")
    if status in (400, 422):
        raise GitHubError("rejected", f"GitHub rejected the request ({status}).")
    raise GitHubError("unavailable", f"GitHub answered {status}.")


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError as exc:
        raise GitHubError("malformed", "GitHub's reply was not JSON.") from exc
    if not isinstance(body, dict):
        raise GitHubError("malformed", "GitHub's reply was not an object.")
    return body


@dataclass(frozen=True)
class GitHubLink:
    gateway: GitHubGateway
    repo: str
    branch: str


TokenReader = Callable[[str], str | None]


def build_github(
    settings: Settings,
    read_token: TokenReader = read_generic_credential,
    transport: httpx.BaseTransport | None = None,
) -> GitHubLink | None:
    """None unless a valid repo is set and a token is available: GITHUB_SYNC_TOKEN when set (the
    hosted instance), else Credential Manager."""
    repo = settings.github_sync_repo
    if not repo or not REPO_PATTERN.match(repo):
        return None
    if settings.github_sync_token is not None:
        token = settings.github_sync_token.get_secret_value().strip()
    else:
        token = read_token(settings.github_token_credential)
    if not token:
        return None
    client = GitHubClient(repo, settings.github_sync_branch, token, transport)
    return GitHubLink(client, repo, settings.github_sync_branch)
