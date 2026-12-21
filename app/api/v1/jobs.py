"""Jobs: manual import, search, details, scoring and score explanations."""

from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser, LLMProviders
from app.schemas.common import (
    Envelope,
    Pagination,
    error_responses,
    page_meta,
    success_response,
)
from app.schemas.job_matching import ExplanationResponse, MatchScoreResponse
from app.schemas.jobs import JobDetail, JobImportInput, JobSearchParams, JobSummary, JobUpdate
from app.services import job_matching_service, job_service

router = APIRouter(prefix="/jobs", tags=["jobs"])


@router.post(
    "/import",
    summary="Import a job description entered by hand",
    description=(
        "201 with `meta.duplicate: false` for a new job; 200 with `meta.duplicate: true` and "
        "the existing job when the URL or the content was imported before."
    ),
    status_code=status.HTTP_201_CREATED,
    responses={200: {"description": "Duplicate: the existing job"}, **error_responses(401, 422)},
)
def import_job(
    body: JobImportInput, response: Response, _: CurrentUser, db: DbSession
) -> Envelope[JobDetail]:
    job, duplicate = job_service.import_job(db, body)
    if duplicate:
        response.status_code = status.HTTP_200_OK
    return success_response(
        JobDetail.model_validate(job),
        message="Job already imported." if duplicate else "Job imported.",
        meta={"duplicate": duplicate},
    )


@router.get(
    "",
    summary="Search jobs",
    description="`q` searches title and description; `company` and `location` match substrings.",
    responses=error_responses(401, 422),
)
def search_jobs(
    _: CurrentUser, db: DbSession, params: Annotated[JobSearchParams, Query()]
) -> Envelope[list[JobSummary]]:
    jobs, total = job_service.search_jobs(db, params)
    return success_response(
        [JobSummary.model_validate(job) for job in jobs], meta=page_meta(params, total)
    )


@router.get(
    "/recommendations",
    summary="Recommended jobs",
    description=(
        "Open jobs (`new` or `active`) whose latest match score is 60 or more (bands "
        "`suitable` and `strong`), best first. Only evaluated jobs appear."
    ),
    responses=error_responses(401, 422),
)
def recommend_jobs(_: CurrentUser, db: DbSession, params: Pagination) -> Envelope[list[JobSummary]]:
    jobs, total = job_service.recommend_jobs(db, params)
    return success_response(
        [JobSummary.model_validate(job) for job in jobs], meta=page_meta(params, total)
    )


@router.get(
    "/{job_id}",
    summary="Job details with sources and the latest match score",
    responses=error_responses(401, 404),
)
def get_job(job_id: str, _: CurrentUser, db: DbSession) -> Envelope[JobDetail]:
    return success_response(JobDetail.model_validate(job_service.get_job(db, job_id)))


@router.patch(
    "/{job_id}",
    summary="Edit a job",
    description=(
        "Only the fields sent change; null clears an optional field. `company_name` moves the "
        "job to that company. `status` cannot be `applied`, and an applied job's status is fixed "
        "(409). Existing match scores are kept: evaluate again to score the new text. 409 if "
        "another job has the same company, title and description."
    ),
    responses=error_responses(401, 404, 409, 422),
)
def update_job(job_id: str, body: JobUpdate, _: CurrentUser, db: DbSession) -> Envelope[JobDetail]:
    job = job_service.update_job(db, job_id, body)
    return success_response(JobDetail.model_validate(job), message="Job updated.")


@router.delete(
    "/{job_id}",
    summary="Delete a job",
    description=(
        "Hard delete with its sources and match scores. 409 while the job has an application."
    ),
    responses=error_responses(401, 404, 409),
)
def delete_job(job_id: str, _: CurrentUser, db: DbSession) -> Envelope[None]:
    job_service.delete_job(db, job_id)
    return success_response(None, message="Job deleted.")


@router.post(
    "/{job_id}/evaluate",
    summary="Score the job against the profile and skills",
    description=(
        "Deterministic: the same job, profile and skills give the same score under the same "
        "`scoring_model_version`. Each call stores a new score, and the newest is the job's "
        "`match_score`. `explanation` is null until `POST jobs/{id}/explain`."
    ),
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(401, 404),
)
def evaluate_job(job_id: str, _: CurrentUser, db: DbSession) -> Envelope[MatchScoreResponse]:
    score = job_matching_service.evaluate_job(db, job_id)
    return success_response(MatchScoreResponse.model_validate(score), message="Job evaluated.")


@router.post(
    "/{job_id}/explain",
    summary="Explain the job's current match score in words",
    description=(
        "The LLM explains the newest score; it never changes it. The explanation may cite only "
        "the score's matched and missing skills and only numbers from the score. Stored on the "
        "score (asking again rewrites it). Runs as agent run `run_id`. 409 if the job has no "
        "score yet; 503 `PROVIDER_UNAVAILABLE` or `PROVIDER_QUOTA_EXCEEDED` (with `run_id`) "
        "leaves the previous explanation."
    ),
    responses=error_responses(401, 404, 409, 503),
)
def explain_job(
    job_id: str, _: CurrentUser, db: DbSession, providers: LLMProviders
) -> Envelope[ExplanationResponse]:
    explained = job_matching_service.explain_job(db, providers, job_id)
    data = ExplanationResponse(
        run_id=explained.run_id, score=MatchScoreResponse.model_validate(explained.score)
    )
    return success_response(data, message="Match explained.")
