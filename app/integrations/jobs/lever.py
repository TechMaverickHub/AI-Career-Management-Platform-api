"""Lever Postings API (public, read-only, no authentication).

`GET https://api.lever.co/v0/postings/{site}?mode=json&skip=N&limit=N` lists a company's
published postings. Documented at https://github.com/lever/postings-api. `createdAt` has no
documented unit, so it is not used.
"""

from typing import Any

import httpx

from app.integrations.jobs.base import MAX_POSTINGS_PER_BOARD, CollectedJob, JobSourceError
from app.integrations.jobs.http import get_json
from app.integrations.jobs.text import html_to_text

BASE_URL = "https://api.lever.co/v0/postings"
PAGE_SIZE = 100


class LeverAdapter:
    name = "lever"

    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def collect(self, board: str) -> list[CollectedJob]:
        jobs: list[CollectedJob] = []
        for skip in range(0, MAX_POSTINGS_PER_BOARD, PAGE_SIZE):
            page = self._page(board, skip)
            jobs.extend(job for job in map(_job, page) if job is not None)
            if len(page) < PAGE_SIZE:  # no cursor or total is documented: a short page ends it
                break
        return jobs

    def _page(self, board: str, skip: int) -> list[Any]:
        params = {"mode": "json", "skip": skip, "limit": PAGE_SIZE}
        body = get_json(self._client, f"{BASE_URL}/{board}", params)
        if not isinstance(body, list):
            raise JobSourceError("malformed", "The job board's reply had no posting list.")
        return body


def _job(item: Any) -> CollectedJob | None:
    if not isinstance(item, dict) or not item.get("text") or not item.get("hostedUrl"):
        return None
    categories = item.get("categories") if isinstance(item.get("categories"), dict) else {}
    return CollectedJob(
        title=str(item["text"]),
        description=_description(item),
        url=str(item["hostedUrl"]),
        location=str(categories["location"]) if categories.get("location") else None,
    )


def _description(item: dict[str, Any]) -> str:
    """The plain-text parts, in page order: description, the lists, the closing text."""
    parts = [str(item.get("descriptionPlain") or "")]
    for entry in item.get("lists") or []:
        if isinstance(entry, dict):
            parts.append(str(entry.get("text") or ""))
            parts.append(html_to_text(str(entry.get("content") or "")))
    parts.append(str(item.get("additionalPlain") or ""))
    return "\n".join(part.strip() for part in parts if part and part.strip())
