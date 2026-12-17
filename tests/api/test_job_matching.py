from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.audit import AuditEvent
from app.models.company import Company
from app.models.job import Job
from app.models.job_match import JobMatchScore

JOBS = "/api/v1/jobs"
PROFILE = "/api/v1/career-profile"
SKILLS = "/api/v1/skills"
EXPECTED_SALARY = 3_100_000

PROFILE_BODY: dict[str, Any] = {
    "target_roles": ["AI Engineer"],
    "experience_years": 4,
    "preferred_locations": ["Bengaluru", "Remote"],
    "expected_salary": EXPECTED_SALARY,
}
JOB_BODY: dict[str, Any] = {
    "title": "Senior AI Engineer",
    "company_name": "Acme",
    "description": "Build RAG services in Python with LangGraph, deployed on Kubernetes.",
    "location": "Bengaluru, India",
    "experience_min": 3,
    "experience_max": 6,
    "salary_min": 2_500_000,
    "salary_max": 3_100_000,
    "salary_type": "annual",
}


def _import(client: TestClient, headers: dict[str, str], **overrides: Any) -> str:
    response = client.post(f"{JOBS}/import", headers=headers, json=JOB_BODY | overrides)
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


def _evaluate(client: TestClient, headers: dict[str, str], job_id: str) -> dict[str, Any]:
    response = client.post(f"{JOBS}/{job_id}/evaluate", headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["data"]


@pytest.fixture
def profile(client: TestClient, auth_headers: dict[str, str]) -> None:
    assert client.put(PROFILE, headers=auth_headers, json=PROFILE_BODY).status_code == 200
    for name in ("python", "LangGraph", "RAG"):
        assert client.post(SKILLS, headers=auth_headers, json={"name": name}).status_code == 201


@pytest.mark.parametrize("method", ["post"])
def test_evaluate_requires_a_token(client: TestClient, method: str) -> None:
    assert client.request(method, f"{JOBS}/x/evaluate").status_code == 401


def test_evaluate_unknown_job_is_404(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.post(f"{JOBS}/nope/evaluate", headers=auth_headers)

    assert response.status_code == 404
    assert response.json()["error"]["message"] == "Job not found."


@pytest.mark.usefixtures("profile")
def test_evaluate_scores_every_factor(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    job_id = _import(client, auth_headers)
    company = db_session.scalars(select(Company)).one()
    company.credibility_status = "verified"
    db_session.commit()

    score = _evaluate(client, auth_headers, job_id)

    assert score["job_id"] == job_id
    # technical: python, LangGraph, RAG of those + Kubernetes → 3 of 4 = 75.
    assert (score["matched_skills"], score["missing_skills"]) == (
        ["LangGraph", "python", "RAG"],
        ["Kubernetes"],
    )
    factors = {
        k: score[k]
        for k in (
            "technical_fit",
            "experience_fit",
            "role_relevance",
            "location_fit",
            "salary_fit",
            "company_quality",
        )
    }
    assert factors == {
        "technical_fit": 75,
        "experience_fit": 100,
        "role_relevance": 100,
        "location_fit": 100,
        "salary_fit": 100,
        "company_quality": 100,
    }
    assert score["overall_score"] == 91  # (75 * 35 + 100 * 65) / 100 = 91.25
    assert (score["band"], score["is_stretch"]) == ("strong", False)
    assert score["uncertainty"] == []
    assert score["explanation"] is None
    assert score["scoring_model_version"] == "1.0"


def test_missing_data_is_neutral_and_reported(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job_id = _import(
        client,
        auth_headers,
        description="Join a friendly team.",
        location=None,
        experience_min=None,
        experience_max=None,
        salary_min=None,
        salary_max=None,
        salary_type=None,
    )

    score = _evaluate(client, auth_headers, job_id)  # no profile, no skills

    assert score["overall_score"] == 50
    assert score["band"] == "secondary"
    assert {u["factor"]: u["reason"] for u in score["uncertainty"]} == {
        "technical_fit": "no_skills_detected",
        "experience_fit": "profile_experience_missing",
        "role_relevance": "profile_roles_missing",
        "location_fit": "job_location_missing",
        "salary_fit": "job_salary_missing",
        "company_quality": "company_unverified",
    }


def test_evaluating_does_not_create_the_profile(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    job_id = _import(client, auth_headers)

    _evaluate(client, auth_headers, job_id)

    overview = client.get("/api/v1/dashboard/overview", headers=auth_headers).json()["data"]
    assert overview["profile"]["updated_at"] is None


@pytest.mark.usefixtures("profile")
def test_a_stretch_role_is_labelled(client: TestClient, auth_headers: dict[str, str]) -> None:
    job_id = _import(client, auth_headers, experience_min=6, experience_max=9)

    score = _evaluate(client, auth_headers, job_id)

    assert score["is_stretch"] is True
    assert score["experience_fit"] == 50  # two years short


@pytest.mark.usefixtures("profile")
def test_re_evaluation_keeps_history_and_the_newest_is_current(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    job_id = _import(client, auth_headers)
    first = _evaluate(client, auth_headers, job_id)
    client.post(SKILLS, headers=auth_headers, json={"name": "Kubernetes"})

    second = _evaluate(client, auth_headers, job_id)
    detail = client.get(f"{JOBS}/{job_id}", headers=auth_headers).json()["data"]
    listed = client.get(JOBS, headers=auth_headers).json()["data"][0]

    assert second["technical_fit"] == 100 > first["technical_fit"]
    assert detail["latest_match"]["id"] == second["id"]
    assert listed["match_score"] == second["overall_score"]
    stored = db_session.scalars(select(JobMatchScore).where(JobMatchScore.job_id == job_id)).all()
    assert len(stored) == 2


def test_unscored_jobs_have_no_score(client: TestClient, auth_headers: dict[str, str]) -> None:
    job_id = _import(client, auth_headers)

    detail = client.get(f"{JOBS}/{job_id}", headers=auth_headers).json()["data"]
    listed = client.get(JOBS, headers=auth_headers).json()["data"][0]

    assert detail["latest_match"] is None
    assert listed["match_score"] is None
    assert "latest_match" not in listed  # the list carries only the number


@pytest.mark.usefixtures("profile")
def test_min_score_filters_on_the_latest_score(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    good = _import(client, auth_headers)
    weak = _import(
        client,
        auth_headers,
        title="Sales Manager",
        description="Sell. Java and Kotlin.",
        location="Mumbai",
    )
    _import(client, auth_headers, title="Unscored", description="Never evaluated.")
    good_score = _evaluate(client, auth_headers, good)["overall_score"]
    weak_score = _evaluate(client, auth_headers, weak)["overall_score"]

    def listed(min_score: int) -> set[str]:
        response = client.get(JOBS, headers=auth_headers, params={"min_score": min_score})
        assert response.status_code == 200
        return {j["id"] for j in response.json()["data"]}

    assert weak_score < 60 <= good_score
    assert listed(0) == {good, weak}  # unscored left out
    assert listed(60) == {good}
    assert listed(100) == set()
    for bad in (-1, 101):
        response = client.get(JOBS, headers=auth_headers, params={"min_score": bad})
        assert response.status_code == 422


@pytest.mark.usefixtures("profile")
def test_audit_records_the_result_without_salary(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    job_id = _import(client, auth_headers)

    score = _evaluate(client, auth_headers, job_id)

    event = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "job.evaluated")
    ).one()
    assert event.entity_id == job_id
    assert event.event_metadata == {
        "overall_score": score["overall_score"],
        "band": score["band"],
        "scoring_model_version": "1.0",
    }
    assert str(EXPECTED_SALARY) not in str(event.event_metadata) + event.summary


@pytest.mark.usefixtures("profile")
def test_scores_are_deleted_with_their_job(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    job_id = _import(client, auth_headers)
    _evaluate(client, auth_headers, job_id)

    db_session.delete(db_session.get(Job, job_id))
    db_session.commit()

    assert db_session.scalars(select(JobMatchScore)).first() is None


@pytest.mark.usefixtures("profile")
def test_recommendations_are_open_suitable_jobs_best_first(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    best = _import(client, auth_headers)
    good = _import(client, auth_headers, title="AI Engineer", location="Hyderabad")
    weak = _import(
        client,
        auth_headers,
        title="Sales Manager",
        description="Sell. Java and Kotlin.",
        location="Mumbai",
    )
    archived = _import(client, auth_headers, title="AI Engineer II")
    _import(client, auth_headers, title="Never scored", description="Python and RAG.")
    scores = {
        job: _evaluate(client, auth_headers, job)["overall_score"]
        for job in (best, good, weak, archived)
    }
    db_session.get(Job, archived).status = "archived"
    db_session.commit()

    response = client.get(f"{JOBS}/recommendations", headers=auth_headers)

    assert response.status_code == 200
    assert scores[best] > scores[good] >= 60 > scores[weak]
    assert [j["id"] for j in response.json()["data"]] == [best, good]
    assert response.json()["meta"]["total"] == 2


def test_recommendations_require_a_token(client: TestClient) -> None:
    assert client.get(f"{JOBS}/recommendations").status_code == 401


@pytest.mark.usefixtures("profile")
def test_jobs_sort_by_match_score_with_unscored_last(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    high = _import(client, auth_headers)
    low = _import(client, auth_headers, title="Sales Manager", location="Mumbai")
    unscored = _import(client, auth_headers, title="Unscored", description="Never evaluated.")
    _evaluate(client, auth_headers, high)
    _evaluate(client, auth_headers, low)

    def order(sort: str) -> list[str]:
        response = client.get(JOBS, headers=auth_headers, params={"sort": sort})
        return [j["id"] for j in response.json()["data"]]

    assert order("-match_score") == [high, low, unscored]
    assert order("match_score") == [low, high, unscored]
