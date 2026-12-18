"""Scheduled jobs started over HTTP (task 022): GitHub Actions' trigger for the hosted API.

The same jobs as `python -m app.cli <job>`, run by the same runner. Authenticated by
`X-Job-Token`, not the user's access token.
"""

from enum import StrEnum

from fastapi import APIRouter, Depends, Request

from app.core.dependencies import AppSettings, require_job_token
from app.schemas.common import Envelope, error_responses, success_response
from app.schemas.scheduled_jobs import JobRunResponse
from app.workflows.jobs import JOBS, JobFailedError, execute_job

router = APIRouter(prefix="/scheduled-jobs", tags=["scheduled-jobs"])

JobName = StrEnum("JobName", {name: name for name in JOBS})


@router.post(
    "/{job}/run",
    summary="Run one scheduled job now",
    description=(
        "Runs the job to completion and returns its one-line summary. Every job is idempotent, "
        "so a repeated call is safe. 403 `JOB_TRIGGER_DISABLED` when `JOB_TRIGGER_TOKEN` is not "
        "set; 401 for a missing or wrong `X-Job-Token`; 500 `JOB_FAILED` with the job's own "
        "error code in `details` when the job fails (audited as `job.failed`)."
    ),
    dependencies=[Depends(require_job_token)],
    responses=error_responses(401, 403, 422, 500),
)
def run_job(job: JobName, request: Request, settings: AppSettings) -> Envelope[JobRunResponse]:
    outcome = execute_job(job.value, settings, request.app.state.session_factory)
    if outcome.error_code is not None:
        raise JobFailedError(job.value, outcome)
    return success_response(JobRunResponse(job=job.value, summary=outcome.message))
