"""Jobs: manual import, search and details."""

from typing import Annotated

from fastapi import APIRouter, Query, Response, status

from app.core.database import DbSession
from app.core.dependencies import CurrentUser
from app.schemas.common import Envelope, error_responses, page_meta, success_response
from app.schemas.jobs import JobDetail, JobImportInput, JobSearchParams, JobSummary
from app.services import job_service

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


@router.get("/{job_id}", summary="Job details with sources", responses=error_responses(401, 404))
def get_job(job_id: str, _: CurrentUser, db: DbSession) -> Envelope[JobDetail]:
    return success_response(JobDetail.model_validate(job_service.get_job(db, job_id)))
