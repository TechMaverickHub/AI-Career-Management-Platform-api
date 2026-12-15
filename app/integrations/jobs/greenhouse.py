"""Greenhouse Job Board API (public, read-only, no authentication for GET).

`GET https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true` lists a board's
jobs; `content=true` adds the description, HTML-escaped. Documented at
https://developers.greenhouse.io/job-board.html.
"""

from typing import Any

import httpx

from app.integrations.jobs.base import MAX_POSTINGS_PER_BOARD, CollectedJob, JobSourceError
from app.integrations.jobs.http import get_json
from app.integrations.jobs.text import escaped_html_to_text

BASE_URL = "https://boards-api.greenhouse.io/v1/boards"


class GreenhouseAdapter:
    name = "greenhouse"

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def collect(self, board: str) -> list[CollectedJob]:
        body = get_json(self._client, f"{BASE_URL}/{board}/jobs", {"content": "true"})
        if not isinstance(body, dict) or not isinstance(body.get("jobs"), list):
            raise JobSourceError("malformed", "The job board's reply had no job list.")
        jobs = [_job(item) for item in body["jobs"][:MAX_POSTINGS_PER_BOARD]]
        return [job for job in jobs if job is not None]


def _job(item: Any) -> CollectedJob | None:
    """None for a posting without a title or a link: it can't be shown or deduplicated."""
    if not isinstance(item, dict) or not item.get("title") or not item.get("absolute_url"):
        return None
    location = item.get("location")
    return CollectedJob(
        title=str(item["title"]),
        description=escaped_html_to_text(str(item.get("content") or "")),
        url=str(item["absolute_url"]),
        location=str(location["name"])
        if isinstance(location, dict) and location.get("name")
        else None,
    )
