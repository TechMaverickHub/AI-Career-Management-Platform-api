"""GitHub contents client against httpx.MockTransport, and the credential reader: no network."""

import base64
import json
import sys

import httpx
import pytest

from app.integrations.github.client import GitHubClient, GitHubError, build_github
from app.integrations.github.credentials import _decode, read_generic_credential
from tests.conftest import make_settings

TOKEN = "github_pat_test"
REPO = "owner/career-sync"


def _client(handler, seen: list[httpx.Request] | None = None) -> GitHubClient:
    def record(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return handler(request)

    return GitHubClient(REPO, "main", TOKEN, httpx.MockTransport(record))


def test_get_file_reads_the_branch() -> None:
    seen: list[httpx.Request] = []
    body = {"sha": "abc", "encoding": "base64", "content": base64.b64encode(b"{}\n").decode()}
    remote = _client(lambda _: httpx.Response(200, json=body), seen).get_file("sync/a.json")

    request = seen[0]
    assert str(request.url) == f"https://api.github.com/repos/{REPO}/contents/sync/a.json?ref=main"
    assert request.headers["Authorization"] == f"Bearer {TOKEN}"
    assert request.headers["X-GitHub-Api-Version"] == "2022-11-28"
    assert (remote.sha, remote.content) == ("abc", b"{}\n")


def test_a_missing_file_is_none() -> None:
    assert _client(lambda _: httpx.Response(404, json={})).get_file("x.json") is None


def test_put_file_sends_base64_branch_and_sha() -> None:
    seen: list[httpx.Request] = []
    reply = {"content": {"sha": "new"}}
    client = _client(lambda _: httpx.Response(200, json=reply), seen)

    assert client.put_file("sync/a.json", b"data", "msg", "old") == "new"
    assert client.put_file("sync/b.json", b"data", "msg", None) == "new"

    first, second = (json.loads(r.content) for r in seen)
    assert seen[0].method == "PUT"
    assert first == {"message": "msg", "content": "ZGF0YQ==", "branch": "main", "sha": "old"}
    assert "sha" not in second


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (401, "unauthorized"),
        (403, "unauthorized"),
        (404, "not_found"),
        (409, "conflict"),
        (422, "rejected"),
        (500, "unavailable"),
    ],
)
def test_put_errors_are_translated_without_the_token(status: int, kind: str) -> None:
    with pytest.raises(GitHubError) as caught:
        _client(lambda _: httpx.Response(status, json={})).put_file("a", b"", "m", None)

    assert caught.value.kind == kind
    assert TOKEN not in str(caught.value)


def test_unreadable_replies_are_malformed() -> None:
    with pytest.raises(GitHubError) as caught:
        _client(lambda _: httpx.Response(200, text="<html>")).get_file("a")
    assert caught.value.kind == "malformed"

    with pytest.raises(GitHubError) as caught:
        _client(lambda _: httpx.Response(200, json={"content": {}})).put_file("a", b"", "m", None)
    assert caught.value.kind == "malformed"


def test_a_connection_failure_is_unavailable() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(GitHubError) as caught:
        _client(fail).get_file("a")

    assert caught.value.kind == "unavailable"


def test_configured_only_with_a_valid_repo_and_a_stored_token() -> None:
    tokens = {"ai-career-platform/github": TOKEN}
    settings = make_settings(github_sync_repo=REPO)

    assert build_github(settings, tokens.get) is not None
    assert build_github(settings, lambda _target: None) is None
    assert build_github(make_settings(), tokens.get) is None
    assert build_github(make_settings(github_sync_repo="owner/../x/y"), tokens.get) is None


def test_a_hosted_token_setting_takes_precedence_over_credential_manager() -> None:
    unused = {"ai-career-platform/github": "stored-token"}
    settings = make_settings(github_sync_repo=REPO, github_sync_token=f" {TOKEN}\n")

    link = build_github(settings, unused.get)

    assert link is not None
    assert link.gateway._client.headers["Authorization"] == f"Bearer {TOKEN}"


def test_credential_decoding() -> None:
    assert _decode("tok€n".encode("utf-16-le")) == "tok€n"
    assert _decode(b"plain-token") == "plain-token"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Credential Manager")
def test_a_missing_credential_is_none() -> None:
    assert read_generic_credential("ai-career-platform/test-missing-credential") is None
