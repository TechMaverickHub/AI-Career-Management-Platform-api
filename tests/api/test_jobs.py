from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.company import Company
from app.models.job import Job

JOBS = "/api/v1/jobs"
IMPORT = f"{JOBS}/import"
ACTIVITY = "/api/v1/dashboard/activity"
OVERVIEW = "/api/v1/dashboard/overview"
APPS = "/api/v1/applications"
LISTING_URL = "https://jobs.example.com/view/42?team=ai"


def _job(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "AI Engineer",
        "company_name": "Acme Corp",
        "description": "Build RAG pipelines with Python and FastAPI.",
    }
    return body | overrides


def _import(client: TestClient, headers: dict[str, str], **overrides: Any) -> dict[str, Any]:
    response = client.post(IMPORT, headers=headers, json=_job(**overrides))
    assert response.status_code in (200, 201), response.text
    return response.json()


def _titles(client: TestClient, headers: dict[str, str], **params: Any) -> list[str]:
    response = client.get(JOBS, headers=headers, params=params)
    assert response.status_code == 200, response.text
    return [job["title"] for job in response.json()["data"]]


@pytest.mark.parametrize(
    ("method", "path"),
    [("post", IMPORT), ("get", JOBS), ("get", f"{JOBS}/some-id")],
)
def test_job_routes_require_a_token(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path, json=_job()).status_code == 401


def test_import_creates_a_job_with_company_and_manual_source(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.post(
        IMPORT,
        headers=auth_headers,
        json=_job(
            job_url=LISTING_URL + "&utm_source=mail",
            location="Bengaluru",
            experience_min=4,
            experience_max=8.5,
            salary_min=2_500_000,
            salary_max=4_000_000,
            salary_type="annual",
            employment_type="full_time",
            company_website="https://acme.example.com",
            published_at="2026-12-01T09:00:00+05:30",
        ),
    )

    assert response.status_code == 201
    body = response.json()
    assert body["meta"] == {"duplicate": False}
    job = body["data"]
    assert job["status"] == "new"
    assert job["company"]["name"] == "Acme Corp"
    assert job["company"]["website"] == "https://acme.example.com"
    assert job["published_at"] == "2026-12-01T03:30:00Z"
    assert job["description"].startswith("Build RAG")
    assert [(s["source_name"], s["source_url"]) for s in job["sources"]] == [
        ("manual", LISTING_URL)
    ]


@pytest.mark.parametrize(
    "second",
    [
        {"job_url": "HTTPS://JOBS.example.com/view/42/?team=ai#apply", "title": "Other title"},
        {"title": "ai  engineer", "company_name": "ACME   corp"},
        {"description": "Build RAG pipelines\nwith Python and FastAPI. "},
    ],
    ids=["same-url-variant", "same-content-other-spacing", "same-text-reflowed"],
)
def test_reimporting_a_listing_returns_the_existing_job(
    client: TestClient, auth_headers: dict[str, str], db_session: Session, second: dict[str, Any]
) -> None:
    first = _import(client, auth_headers, job_url=LISTING_URL)

    response = client.post(IMPORT, headers=auth_headers, json=_job(**second))

    assert response.status_code == 200
    assert response.json()["meta"] == {"duplicate": True}
    assert response.json()["data"]["id"] == first["data"]["id"]
    assert len(db_session.scalars(select(Job)).all()) == 1


def test_duplicate_import_refreshes_last_seen_without_a_new_source(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    first = _import(client, auth_headers, job_url=LISTING_URL)["data"]["sources"][0]

    again = _import(client, auth_headers, job_url=LISTING_URL)["data"]["sources"]

    assert len(again) == 1
    assert again[0]["first_seen_at"] == first["first_seen_at"]
    assert again[0]["last_seen_at"] > first["last_seen_at"]


def test_same_content_from_a_new_url_adds_that_url_as_a_source(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    _import(client, auth_headers)

    job = _import(client, auth_headers, job_url=LISTING_URL)["data"]

    assert [s["source_url"] for s in job["sources"]] == [None, LISTING_URL]


def test_companies_are_shared_by_name_and_backfilled(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    _import(client, auth_headers, company_name="Acme Corp")
    _import(
        client,
        auth_headers,
        title="ML Engineer",
        company_name="acme  CORP",
        company_website="https://acme.example.com",
        company_industry="Fintech",
    )
    _import(
        client,
        auth_headers,
        title="Data Engineer",
        company_name="Acme Corp",
        company_website="https://elsewhere.example.com",
    )

    company = db_session.scalars(select(Company)).one()
    assert company.name == "Acme Corp"  # first spelling kept
    assert (company.website, company.industry) == ("https://acme.example.com", "Fintech")


def test_import_is_recorded_in_the_audit_log_once(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job_id = _import(client, auth_headers)["data"]["id"]
    _import(client, auth_headers)  # duplicate: nothing new happened

    events = client.get(ACTIVITY, headers=auth_headers).json()["data"]
    imported = [e for e in events if e["event_type"] == "job.imported"]

    assert len(imported) == 1
    assert imported[0]["entity_id"] == job_id
    assert imported[0]["summary"] == "Job imported manually."


@pytest.mark.parametrize(
    ("overrides", "field"),
    [
        ({"title": "   "}, "body.title"),
        ({"description": ""}, "body.description"),
        ({"description": "x" * 50_001}, "body.description"),
        ({"job_url": "javascript:alert(1)"}, "body.job_url"),
        ({"job_url": "ftp://example.com/job"}, "body.job_url"),
        ({"company_website": "acme.example.com"}, "body.company_website"),
        ({"status": "applied"}, "body.status"),
        ({"salary_type": "weekly"}, "body.salary_type"),
        ({"experience_min": -1}, "body.experience_min"),
        ({"published_at": "2026-12-01T09:00:00"}, "body.published_at"),
        ({"experience_min": 8, "experience_max": 4}, "body"),
        ({"salary_min": 5, "salary_max": 4, "salary_type": "annual"}, "body"),
        ({"salary_min": 2_000_000}, "body"),
        (
            {"published_at": "2026-12-02T00:00:00Z", "expires_at": "2026-12-01T00:00:00Z"},
            "body",
        ),
    ],
    ids=[
        "blank-title",
        "empty-description",
        "description-too-long",
        "javascript-url",
        "ftp-url",
        "website-without-scheme",
        "unknown-field",
        "salary-type",
        "negative-experience",
        "naive-datetime",
        "experience-range",
        "salary-range",
        "salary-without-type",
        "expires-before-published",
    ],
)
def test_invalid_imports_are_rejected(
    client: TestClient, auth_headers: dict[str, str], overrides: dict[str, Any], field: str
) -> None:
    response = client.post(IMPORT, headers=auth_headers, json=_job(**overrides))

    assert response.status_code == 422
    assert response.json()["error"]["details"][0]["field"] == field


@pytest.fixture
def three_jobs(client: TestClient, auth_headers: dict[str, str]) -> None:
    _import(
        client,
        auth_headers,
        title="AI Engineer",
        location="Bengaluru",
        published_at="2026-11-01T00:00:00Z",
    )
    _import(
        client,
        auth_headers,
        title="backend engineer",
        company_name="Globex",
        location="Pune",
        description="Python services; 100% remote_ok.",
    )
    _import(
        client,
        auth_headers,
        title="Data Scientist",
        company_name="Initech",
        location="Bengaluru Urban",
        published_at="2026-12-01T00:00:00Z",
        description="Forecasting with LLM features.",
    )


@pytest.mark.usefixtures("three_jobs")
@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({}, ["Data Scientist", "backend engineer", "AI Engineer"]),
        ({"sort": "collected_at"}, ["AI Engineer", "backend engineer", "Data Scientist"]),
        ({"sort": "title"}, ["AI Engineer", "backend engineer", "Data Scientist"]),
        ({"sort": "-title"}, ["Data Scientist", "backend engineer", "AI Engineer"]),
        ({"sort": "published_at"}, ["AI Engineer", "Data Scientist", "backend engineer"]),
        ({"sort": "-published_at"}, ["Data Scientist", "AI Engineer", "backend engineer"]),
        ({"q": "ENGINEER"}, ["backend engineer", "AI Engineer"]),
        ({"q": "llm"}, ["Data Scientist"]),
        ({"q": "100%"}, ["backend engineer"]),
        ({"q": "%"}, ["backend engineer"]),
        ({"q": "_"}, ["backend engineer"]),
        ({"company": "glob"}, ["backend engineer"]),
        ({"location": "bengaluru"}, ["Data Scientist", "AI Engineer"]),
        ({"location": "bengaluru", "q": "scientist"}, ["Data Scientist"]),
        ({"status": "new"}, ["Data Scientist", "backend engineer", "AI Engineer"]),
        ({"status": "applied"}, []),
    ],
)
def test_search_filters_and_sorts(
    client: TestClient, auth_headers: dict[str, str], params: dict[str, Any], expected: list[str]
) -> None:
    assert _titles(client, auth_headers, **params) == expected


@pytest.mark.usefixtures("three_jobs")
def test_search_is_paginated_and_omits_descriptions(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    response = client.get(JOBS, headers=auth_headers, params={"page": 2, "page_size": 2})

    assert response.json()["meta"] == {"page": 2, "page_size": 2, "total": 3}
    jobs = response.json()["data"]
    assert [job["title"] for job in jobs] == ["AI Engineer"]
    assert "description" not in jobs[0]
    assert jobs[0]["company"]["name"] == "Acme Corp"


@pytest.mark.parametrize(
    "params",
    [{"sort": "salary"}, {"status": "open"}, {"page_size": 101}, {"q": "x" * 201}],
    ids=["sort", "status", "page-size", "q-length"],
)
def test_invalid_search_parameters_are_rejected(
    client: TestClient, auth_headers: dict[str, str], params: dict[str, Any]
) -> None:
    assert client.get(JOBS, headers=auth_headers, params=params).status_code == 422


def test_job_details_and_not_found(client: TestClient, auth_headers: dict[str, str]) -> None:
    job_id = _import(client, auth_headers, job_url=LISTING_URL)["data"]["id"]

    found = client.get(f"{JOBS}/{job_id}", headers=auth_headers)
    missing = client.get(f"{JOBS}/no-such-job", headers=auth_headers)

    assert found.status_code == 200
    assert found.json()["data"]["sources"][0]["source_url"] == LISTING_URL
    assert missing.status_code == 404
    assert missing.json()["error"] == {
        "code": "NOT_FOUND",
        "message": "Job not found.",
        "details": [],
    }


def test_dashboard_overview_counts_jobs_by_status(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    empty = client.get(OVERVIEW, headers=auth_headers).json()["data"]["jobs"]
    _import(client, auth_headers)
    _import(client, auth_headers, title="ML Engineer")

    jobs = client.get(OVERVIEW, headers=auth_headers).json()["data"]["jobs"]

    assert empty["total"] == 0
    assert set(empty["by_status"]) == {
        "new",
        "active",
        "applied",
        "archived",
        "expired",
        "manual_review",
    }
    assert jobs["total"] == 2
    assert jobs["by_status"]["new"] == 2


def _patch(client: TestClient, headers: dict[str, str], job_id: str, **body: Any) -> Any:
    return client.patch(f"{JOBS}/{job_id}", headers=headers, json=body)


def test_edit_and_delete_routes_require_a_token(client: TestClient) -> None:
    assert client.patch(f"{JOBS}/some-id", json={"title": "x"}).status_code == 401
    assert client.delete(f"{JOBS}/some-id").status_code == 401


def test_patch_changes_only_the_fields_sent_and_clears_with_null(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job_id = _import(client, auth_headers, location="Pune", employment_type="contract")["data"][
        "id"
    ]

    response = _patch(client, auth_headers, job_id, title="Senior AI Engineer", location=None)

    data = response.json()["data"]
    assert response.status_code == 200
    assert data["title"] == "Senior AI Engineer"
    assert data["location"] is None
    assert data["employment_type"] == "contract"  # not sent: unchanged
    assert data["description"] == "Build RAG pipelines with Python and FastAPI."
    assert client.get(f"{JOBS}/{job_id}", headers=auth_headers).json()["data"]["title"] == (
        "Senior AI Engineer"
    )


def test_patch_company_name_moves_the_job_to_that_company(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    job_id = _import(client, auth_headers)["data"]["id"]

    data = _patch(client, auth_headers, job_id, company_name="Globex").json()["data"]

    assert data["company"]["name"] == "Globex"
    assert {c.name for c in db_session.scalars(select(Company))} == {"Acme Corp", "Globex"}


@pytest.mark.parametrize(
    "body",
    [
        {"title": None},
        {"company_name": None},
        {"description": None},
        {"status": None},
        {"status": "applied"},
        {"unknown": 1},
        {"job_url": "javascript:alert(1)"},
    ],
)
def test_patch_rejects_invalid_input(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any]
) -> None:
    job_id = _import(client, auth_headers)["data"]["id"]
    assert _patch(client, auth_headers, job_id, **body).status_code == 422


def test_patch_checks_ranges_against_the_stored_values(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job_id = _import(
        client, auth_headers, salary_min=2_000_000, salary_max=3_000_000, salary_type="annual"
    )["data"]["id"]

    reversed_range = _patch(client, auth_headers, job_id, salary_max=1_000_000)
    no_type = _patch(client, auth_headers, job_id, salary_type=None)

    assert reversed_range.status_code == 422
    assert no_type.status_code == 422
    stored = client.get(f"{JOBS}/{job_id}", headers=auth_headers).json()["data"]
    assert (stored["salary_max"], stored["salary_type"]) == (3_000_000, "annual")


def test_patch_into_another_jobs_identity_is_a_conflict(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    _import(client, auth_headers)
    other_id = _import(client, auth_headers, title="ML Engineer")["data"]["id"]

    response = _patch(client, auth_headers, other_id, title="AI Engineer")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"
    assert "ML Engineer" in _titles(client, auth_headers)


def test_patch_status_moves_freely_but_an_applied_job_is_fixed(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job_id = _import(client, auth_headers)["data"]["id"]

    archived = _patch(client, auth_headers, job_id, status="archived")
    client.post(APPS, headers=auth_headers, json={"job_id": job_id, "status": "applied"})
    blocked = _patch(client, auth_headers, job_id, status="active")
    still_editable = _patch(client, auth_headers, job_id, title="Renamed")

    assert archived.json()["data"]["status"] == "archived"
    assert blocked.status_code == 409
    assert still_editable.status_code == 200
    assert still_editable.json()["data"]["status"] == "applied"


def test_patch_unknown_job_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert _patch(client, auth_headers, "missing", title="x").status_code == 404


def test_delete_removes_the_job_with_its_sources_and_scores(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    job_id = _import(client, auth_headers)["data"]["id"]
    client.post(f"{JOBS}/{job_id}/evaluate", headers=auth_headers)

    response = client.delete(f"{JOBS}/{job_id}", headers=auth_headers)

    assert response.status_code == 200
    assert response.json()["data"] is None
    assert client.get(f"{JOBS}/{job_id}", headers=auth_headers).status_code == 404
    assert db_session.scalars(select(Job)).all() == []
    assert client.delete(f"{JOBS}/{job_id}", headers=auth_headers).status_code == 404


def test_delete_is_refused_while_the_job_has_an_application(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job_id = _import(client, auth_headers)["data"]["id"]
    application = client.post(APPS, headers=auth_headers, json={"job_id": job_id}).json()["data"]

    refused = client.delete(f"{JOBS}/{job_id}", headers=auth_headers)
    client.delete(f"{APPS}/{application['id']}", headers=auth_headers)
    allowed = client.delete(f"{JOBS}/{job_id}", headers=auth_headers)

    assert refused.status_code == 409
    assert allowed.status_code == 200


def test_edit_and_delete_are_audited_without_the_job_text(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job_id = _import(client, auth_headers)["data"]["id"]
    _patch(client, auth_headers, job_id, title="Secret Title", company_name="Globex")
    client.delete(f"{JOBS}/{job_id}", headers=auth_headers)

    events = client.get(ACTIVITY, headers=auth_headers).json()["data"]
    by_type = {e["event_type"]: e for e in events if e["entity_id"] == job_id}

    assert by_type["job.updated"]["metadata"] == {"fields": ["company_name", "title"]}
    assert by_type["job.deleted"]["summary"] == "Job deleted."
    assert "Secret Title" not in str(events)
