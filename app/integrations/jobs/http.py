"""Shared HTTP handling for job-board APIs: one GET, errors translated into JobSourceError."""

from typing import Any

import httpx

from app.integrations.jobs.base import JobSourceError


def get_json(client: httpx.Client, url: str, params: dict[str, Any]) -> Any:
    try:
        response = client.get(url, params=params)
    except httpx.HTTPError as exc:  # timeouts, connection errors
        raise JobSourceError("unavailable", "The job board could not be reached.") from exc
    if response.status_code == 404:
        raise JobSourceError("not_found", "The job board was not found.")
    if response.status_code >= 400:
        raise JobSourceError("unavailable", f"The job board answered {response.status_code}.")
    try:
        return response.json()
    except ValueError as exc:
        raise JobSourceError("malformed", "The job board's reply was not JSON.") from exc
