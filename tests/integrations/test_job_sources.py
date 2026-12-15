"""Greenhouse and Lever adapters against httpx.MockTransport: no network."""

from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.integrations.jobs.base import JobSourceError
from app.integrations.jobs.registry import build_job_sources
from app.integrations.jobs.text import html_to_text

Handler = Callable[[httpx.Request], httpx.Response]


def _sources(handler: Handler, seen: list[httpx.Request] | None = None) -> dict[str, Any]:
    def record(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return handler(request)

    return build_job_sources(httpx.MockTransport(record))


GREENHOUSE_JOB = {
    "id": 1,
    "title": "AI Engineer",
    "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
    "location": {"name": "Bengaluru"},
    "content": "&lt;p&gt;Build &lt;strong&gt;RAG&lt;/strong&gt; services.&lt;/p&gt;"
    "&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;/ul&gt;",
}


def test_greenhouse_lists_a_board_with_content() -> None:
    seen: list[httpx.Request] = []
    body = {"jobs": [GREENHOUSE_JOB, {"id": 2, "title": "", "absolute_url": "x"}, "junk"]}

    jobs = _sources(lambda _: httpx.Response(200, json=body), seen)["greenhouse"].collect("acme")

    assert str(seen[0].url) == "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"
    assert len(jobs) == 1  # postings without a title or link are skipped
    job = jobs[0]
    assert (job.title, job.url, job.location) == (
        "AI Engineer",
        "https://boards.greenhouse.io/acme/jobs/1",
        "Bengaluru",
    )
    assert job.description == "Build RAG services.\n- Python"


def test_lever_pages_until_a_short_page() -> None:
    def posting(n: int) -> dict[str, Any]:
        return {
            "text": f"Engineer {n}",
            "hostedUrl": f"https://jobs.lever.co/acme/{n}",
            "categories": {"location": "Remote"},
            "descriptionPlain": "About the role.",
            "lists": [{"text": "You will", "content": "<li>Ship APIs</li>"}],
            "additionalPlain": "Apply today.",
        }

    def handler(request: httpx.Request) -> httpx.Response:
        skip = int(request.url.params["skip"])
        count = 100 if skip == 0 else 3
        return httpx.Response(200, json=[posting(skip + n) for n in range(count)])

    seen: list[httpx.Request] = []
    jobs = _sources(handler, seen)["lever"].collect("acme")

    assert len(jobs) == 103
    assert [r.url.params["skip"] for r in seen] == ["0", "100"]
    assert seen[0].url.params["mode"] == "json"
    assert jobs[0].description == "About the role.\nYou will\n- Ship APIs\nApply today."
    assert jobs[0].location == "Remote"


@pytest.mark.parametrize(
    ("response", "kind"),
    [
        (httpx.Response(404), "not_found"),
        (httpx.Response(503), "unavailable"),
        (httpx.Response(200, text="<html>"), "malformed"),
        (httpx.Response(200, json={"no_jobs": []}), "malformed"),
    ],
)
@pytest.mark.parametrize("provider", ["greenhouse", "lever"])
def test_failures_are_translated(provider: str, response: httpx.Response, kind: str) -> None:
    with pytest.raises(JobSourceError) as caught:
        _sources(lambda _: response)[provider].collect("acme")

    assert caught.value.kind == kind


def test_a_connection_failure_is_unavailable() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(JobSourceError) as caught:
        _sources(fail)["greenhouse"].collect("acme")

    assert caught.value.kind == "unavailable"


def test_html_to_text() -> None:
    assert html_to_text("<h2>Role</h2><p>Build  things<br>fast</p>") == "Role\nBuild things\nfast"
    assert html_to_text("") == ""
