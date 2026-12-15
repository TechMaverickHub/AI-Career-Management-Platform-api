"""The job sources this app may read, registered in one place (chosen in task 016).

A new source is a new entry here, never a branch in the collection service.
"""

import httpx

from app.integrations.jobs.base import JobSourceAdapter
from app.integrations.jobs.greenhouse import GreenhouseAdapter
from app.integrations.jobs.lever import LeverAdapter

SOURCE_NAMES = ("greenhouse", "lever")
TIMEOUT_SECONDS = 20.0


def build_job_sources(transport: httpx.BaseTransport | None = None) -> dict[str, JobSourceAdapter]:
    client = httpx.Client(timeout=TIMEOUT_SECONDS, transport=transport, follow_redirects=False)
    return {"greenhouse": GreenhouseAdapter(client), "lever": LeverAdapter(client)}
