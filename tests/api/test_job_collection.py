from datetime import timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.integrations.jobs.base import CollectedJob, JobSourceError
from app.models.audit import AuditEvent
from app.models.base import utc_now
from app.models.job import JobSource
from app.models.job_feed import JobCollectionRun
from tests.fakes import FakeJobSource

JOBS = "/api/v1/jobs"
FEEDS = f"{JOBS}/feeds"
AI_JOB = CollectedJob(
    title="AI Engineer",
    description="Build RAG services in Python with LangGraph.",
    url="https://boards.greenhouse.io/acme/jobs/1",
    location="Bengaluru",
)
DATA_JOB = CollectedJob(
    title="Data Engineer",
    description="Python and Airflow pipelines.",
    url="https://boards.greenhouse.io/acme/jobs/2",
    location="Remote",
)


@pytest.fixture
def greenhouse(app: FastAPI) -> FakeJobSource:
    return app.state.job_sources["greenhouse"]


@pytest.fixture
def lever(app: FastAPI) -> FakeJobSource:
    return app.state.job_sources["lever"]


def _feed(client: TestClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    payload = {"provider": "greenhouse", "board": "acme", "company_name": "Acme"} | body
    response = client.post(FEEDS, headers=headers, json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _refresh(client: TestClient, headers: dict[str, str]) -> dict[str, Any]:
    response = client.post(f"{JOBS}/refresh", headers=headers)
    assert response.status_code == 202, response.text
    run_id = response.json()["data"]["run_id"]  # the background task has run by now
    return client.get(f"{JOBS}/collection-runs/{run_id}", headers=headers).json()["data"]


def _jobs(client: TestClient, headers: dict[str, str], **params: str) -> list[dict[str, Any]]:
    return client.get(JOBS, headers=headers, params=params).json()["data"]


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", FEEDS),
        ("post", FEEDS),
        ("patch", f"{FEEDS}/x"),
        ("delete", f"{FEEDS}/x"),
        ("post", f"{JOBS}/refresh"),
        ("get", f"{JOBS}/collection-runs/x"),
        ("get", f"{JOBS}/market-insights"),
    ],
)
def test_endpoints_need_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def test_feed_management(client: TestClient, auth_headers: dict[str, str]) -> None:
    feed = _feed(client, auth_headers)

    duplicate = client.post(
        FEEDS,
        headers=auth_headers,
        json={"provider": "greenhouse", "board": "acme", "company_name": "X"},
    )
    patched = client.patch(f"{FEEDS}/{feed['id']}", headers=auth_headers, json={"enabled": False})

    assert (feed["last_status"], feed["enabled"]) == ("never", True)
    assert duplicate.status_code == 409
    assert patched.json()["data"]["enabled"] is False
    assert [f["id"] for f in client.get(FEEDS, headers=auth_headers).json()["data"]] == [feed["id"]]
    assert client.delete(f"{FEEDS}/{feed['id']}", headers=auth_headers).status_code == 204
    assert client.delete(f"{FEEDS}/{feed['id']}", headers=auth_headers).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {"provider": "workday", "board": "acme", "company_name": "Acme"},
        {"provider": "lever", "board": "../admin", "company_name": "Acme"},
        {"provider": "lever", "board": "acme?x=1", "company_name": "Acme"},
        {"provider": "lever", "board": "acme", "company_name": ""},
    ],
)
def test_invalid_feeds_are_refused(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, str]
) -> None:
    assert client.post(FEEDS, headers=auth_headers, json=body).status_code == 422


def test_refresh_needs_an_enabled_feed(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert client.post(f"{JOBS}/refresh", headers=auth_headers).status_code == 409


def test_a_refresh_collects_and_deduplicates(
    client: TestClient, auth_headers: dict[str, str], greenhouse: FakeJobSource
) -> None:
    manual = {
        "title": "AI Engineer",
        "company_name": "Acme",
        "description": "Pasted.",
        "job_url": AI_JOB.url,
    }
    client.post(f"{JOBS}/import", headers=auth_headers, json=manual)
    _feed(client, auth_headers)
    greenhouse.boards["acme"] = [AI_JOB, DATA_JOB]

    run = _refresh(client, auth_headers)

    assert run["status"] == "completed"
    assert run["feed_results"][0] | {"feed_id": None} == {
        "feed_id": None,
        "provider": "greenhouse",
        "board": "acme",
        "status": "ok",
        "error": None,
        "fetched": 2,
        "created": 1,
        "seen": 1,
    }
    jobs = {job["title"]: job for job in _jobs(client, auth_headers)}
    assert set(jobs) == {"AI Engineer", "Data Engineer"}  # the pasted JD was the same posting
    detail = client.get(f"{JOBS}/{jobs['AI Engineer']['id']}", headers=auth_headers).json()["data"]
    assert {s["source_name"] for s in detail["sources"]} == {"manual", "greenhouse:acme"}
    assert jobs["Data Engineer"]["company"]["name"] == "Acme"
    feed = client.get(FEEDS, headers=auth_headers).json()["data"][0]
    assert (feed["last_status"], feed["last_collected_at"] is not None) == ("ok", True)

    again = _refresh(client, auth_headers)  # idempotent
    assert (again["feed_results"][0]["created"], again["feed_results"][0]["seen"]) == (0, 2)
    assert len(_jobs(client, auth_headers)) == 2


def test_jobs_a_feed_stops_listing_expire_and_come_back(
    client: TestClient, auth_headers: dict[str, str], greenhouse: FakeJobSource
) -> None:
    _feed(client, auth_headers)
    greenhouse.boards["acme"] = [AI_JOB, DATA_JOB]
    _refresh(client, auth_headers)

    greenhouse.boards["acme"] = [AI_JOB]
    run = _refresh(client, auth_headers)
    statuses = {job["title"]: job["status"] for job in _jobs(client, auth_headers)}
    greenhouse.boards["acme"] = [AI_JOB, DATA_JOB]
    _refresh(client, auth_headers)
    back = {job["title"]: job["status"] for job in _jobs(client, auth_headers)}

    assert run["expired"] == 1
    assert statuses == {"AI Engineer": "new", "Data Engineer": "expired"}
    assert back["Data Engineer"] == "active"


def test_a_failing_feed_is_partial_and_expires_nothing(
    client: TestClient,
    auth_headers: dict[str, str],
    greenhouse: FakeJobSource,
    lever: FakeJobSource,
) -> None:
    _feed(client, auth_headers)
    _feed(client, auth_headers, provider="lever", board="beta", company_name="Beta")
    greenhouse.boards["acme"] = [AI_JOB]
    lever.boards["beta"] = [DATA_JOB]
    _refresh(client, auth_headers)
    greenhouse.boards["acme"] = JobSourceError("unavailable", "down")

    run = _refresh(client, auth_headers)

    assert run["status"] == "partial"
    failed = next(r for r in run["feed_results"] if r["provider"] == "greenhouse")
    assert (failed["status"], failed["error"]) == ("failed", "unavailable")
    assert all(job["status"] == "new" for job in _jobs(client, auth_headers))
    feeds = {f["provider"]: f for f in client.get(FEEDS, headers=auth_headers).json()["data"]}
    assert (feeds["greenhouse"]["last_status"], feeds["greenhouse"]["last_error"]) == (
        "failed",
        "unavailable",
    )


def test_every_feed_failing_fails_the_run(client: TestClient, auth_headers: dict[str, str]) -> None:
    _feed(client, auth_headers, board="unknown")

    assert _refresh(client, auth_headers)["status"] == "failed"


def test_unrefreshed_feed_jobs_are_archived(
    client: TestClient,
    auth_headers: dict[str, str],
    greenhouse: FakeJobSource,
    lever: FakeJobSource,
    db_session: Session,
) -> None:
    acme = _feed(client, auth_headers)
    greenhouse.boards["acme"] = [AI_JOB]
    _refresh(client, auth_headers)
    client.delete(f"{FEEDS}/{acme['id']}", headers=auth_headers)
    client.post(
        f"{JOBS}/import",
        headers=auth_headers,
        json={"title": "Old manual", "company_name": "Z", "description": "x"},
    )
    db_session.execute(update(JobSource).values(last_seen_at=utc_now() - timedelta(days=31)))
    db_session.commit()
    _feed(client, auth_headers, provider="lever", board="beta", company_name="Beta")
    lever.boards["beta"] = [DATA_JOB]

    run = _refresh(client, auth_headers)

    statuses = {job["title"]: job["status"] for job in _jobs(client, auth_headers)}
    assert run["archived"] == 1
    assert statuses == {"AI Engineer": "archived", "Data Engineer": "new", "Old manual": "new"}


def test_one_run_at_a_time(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    _feed(client, auth_headers)
    db_session.add(JobCollectionRun())
    stale = JobCollectionRun(started_at=utc_now() - timedelta(hours=1))
    db_session.add(stale)
    db_session.commit()

    assert client.post(f"{JOBS}/refresh", headers=auth_headers).status_code == 409
    db_session.expire_all()
    assert db_session.get(JobCollectionRun, stale.id).status == "failed"  # abandoned


def test_unknown_run_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert client.get(f"{JOBS}/collection-runs/x", headers=auth_headers).status_code == 404


def test_market_insights(
    client: TestClient, auth_headers: dict[str, str], greenhouse: FakeJobSource
) -> None:
    client.post(
        f"{JOBS}/import",
        headers=auth_headers,
        json={
            "title": "ML",
            "company_name": "Beta",
            "description": "Python and Docker.",
            "location": "Remote",
        },
    )
    _feed(client, auth_headers)
    greenhouse.boards["acme"] = [AI_JOB, DATA_JOB]
    _refresh(client, auth_headers)

    insights = client.get(f"{JOBS}/market-insights", headers=auth_headers).json()["data"]

    assert (insights["open_jobs"], insights["new_last_7_days"]) == (3, 3)
    assert insights["top_skills"][0] == {"name": "Python", "jobs": 3}
    assert insights["top_locations"][0] == {"name": "Remote", "jobs": 2}
    assert insights["top_companies"] == [{"name": "Acme", "jobs": 2}, {"name": "Beta", "jobs": 1}]
    assert insights["by_source"] == [
        {"name": "greenhouse", "jobs": 2},
        {"name": "manual", "jobs": 1},
    ]


def test_the_audit_holds_counts_only(
    client: TestClient, auth_headers: dict[str, str], greenhouse: FakeJobSource, db_session: Session
) -> None:
    _feed(client, auth_headers)
    greenhouse.boards["acme"] = [AI_JOB]
    _refresh(client, auth_headers)

    finished = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "jobs.refresh_finished")
    ).one()
    assert finished.event_metadata == {
        "status": "completed",
        "expired": 0,
        "archived": 0,
        "fetched": 1,
        "created": 1,
        "seen": 0,
    }
