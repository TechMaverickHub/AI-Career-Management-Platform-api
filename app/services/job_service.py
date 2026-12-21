"""Importing, finding and reading jobs.

Deduplication: a job is the same listing if any source saw it at the same normalised URL, or
if its fingerprint (company key, title, description) matches. Re-importing it returns the
existing job, so import is safe to retry.
"""

from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ConflictError, FieldValidationError, NotFoundError
from app.integrations.jobs.base import CollectedJob
from app.models.base import utc_now
from app.models.job import JOB_STATUSES, MANUAL_SOURCE, Job, JobSource
from app.repositories import applications_repository
from app.repositories import jobs_repository as repository
from app.repositories.jobs_repository import JobFilters
from app.schemas.common import PageParams
from app.schemas.jobs import (
    MAX_DESCRIPTION,
    JobImportInput,
    JobSearchParams,
    JobUpdate,
    check_job_ranges,
)
from app.services import audit_service, company_service
from app.utils.deduplication import fingerprint, normalise_url

# Recommendations: jobs still open to apply to, at the "suitable" band or better.
OPEN_JOB_STATUSES = repository.OPEN_STATUSES
RECOMMENDATION_MIN_SCORE = 60
# Column sizes (models/job.py): collected text is cut to fit.
TITLE_LENGTH, LOCATION_LENGTH, URL_LENGTH = 200, 200, 2000

# Fields copied from the import body onto the job as they are.
_JOB_FIELDS = (
    "title",
    "description",
    "location",
    "experience_min",
    "experience_max",
    "salary_min",
    "salary_max",
    "salary_type",
    "employment_type",
    "job_url",
    "published_at",
    "expires_at",
)

# Fields the range rules read (schemas.jobs.JobRanges).
_RANGE_FIELDS = (
    "experience_min",
    "experience_max",
    "salary_min",
    "salary_max",
    "salary_type",
    "published_at",
    "expires_at",
)


def import_job(session: Session, data: JobImportInput) -> tuple[Job, bool]:
    """Store a manually entered job. Returns (job, duplicate)."""
    source_url = normalise_url(data.job_url) if data.job_url else None
    job_fingerprint = fingerprint(
        company_service.company_key(data.company_name), data.title, data.description
    )

    existing = _find_duplicate(session, source_url, job_fingerprint)
    if existing is not None:
        _touch_source(session, existing, MANUAL_SOURCE, source_url)
        session.commit()
        return existing, True

    job = Job(
        company=company_service.find_or_create(
            session, data.company_name, data.company_website, data.company_industry
        ),
        fingerprint=job_fingerprint,
        **{field: getattr(data, field) for field in _JOB_FIELDS},
    )
    job.sources.append(JobSource(source_name=MANUAL_SOURCE, source_url=source_url))
    repository.add(session, job)
    audit_service.record_event(
        session,
        "job.imported",
        "Job imported manually.",
        entity_type="job",
        entity_id=job.id,
        metadata={"source": MANUAL_SOURCE},
    )
    session.commit()
    return job, False


def _find_duplicate(session: Session, source_url: str | None, job_fingerprint: str) -> Job | None:
    if source_url is not None:
        by_url = repository.get_job_by_source_url(session, source_url)
        if by_url is not None:
            return by_url
    return repository.get_job_by_fingerprint(session, job_fingerprint)


def upsert_collected(
    session: Session, collected: CollectedJob, company_name: str, source_name: str
) -> bool:
    """Store a job a feed listed, deduplicated like an import. True if it is new. A job seen
    again after it expired is open again. Does not commit (the collection run does)."""
    source_url = normalise_url(collected.url)
    title = collected.title.strip()[:TITLE_LENGTH]
    description = collected.description[:MAX_DESCRIPTION] or title
    job_fingerprint = fingerprint(company_service.company_key(company_name), title, description)
    existing = _find_duplicate(session, source_url, job_fingerprint)
    if existing is not None:
        _touch_source(session, existing, source_name, source_url)
        if existing.status == "expired":
            existing.status = "active"
        return False
    location = collected.location[:LOCATION_LENGTH] if collected.location else None
    job = Job(
        company=company_service.find_or_create(session, company_name),
        fingerprint=job_fingerprint,
        title=title,
        description=description,
        location=location,
        job_url=collected.url[:URL_LENGTH],
    )
    job.sources.append(JobSource(source_name=source_name, source_url=source_url))
    repository.add(session, job)
    return True


def _touch_source(session: Session, job: Job, source_name: str, source_url: str | None) -> None:
    """Record that the job was seen again: a new source, or a later last_seen_at."""
    source = repository.get_source(session, job.id, source_name, source_url)
    if source is None:
        repository.add(session, JobSource(job=job, source_name=source_name, source_url=source_url))
        return
    source.last_seen_at = utc_now()


def search_jobs(session: Session, params: JobSearchParams) -> tuple[Sequence[Job], int]:
    filters = JobFilters(
        q=params.q,
        company=params.company,
        location=params.location,
        status=params.status,
        min_score=params.min_score,
    )
    jobs = repository.search_jobs(session, filters, params.sort, params.offset, params.page_size)
    return jobs, repository.count_jobs(session, filters)


def recommend_jobs(session: Session, params: PageParams) -> tuple[Sequence[Job], int]:
    """Open jobs scoring at least "suitable", best first. Deterministic: scores only."""
    filters = JobFilters(min_score=RECOMMENDATION_MIN_SCORE, statuses=OPEN_JOB_STATUSES)
    sort = "-match_score"
    jobs = repository.search_jobs(session, filters, sort, params.offset, params.page_size)
    return jobs, repository.count_jobs(session, filters)


def get_job(session: Session, job_id: str) -> Job:
    job = repository.get_job(session, job_id)
    if job is None:
        raise NotFoundError("Job")
    return job


def update_job(session: Session, job_id: str, data: JobUpdate) -> Job:
    """Apply the fields sent. Every check runs before the first change."""
    job = get_job(session, job_id)
    changes = data.model_dump(exclude_unset=True)
    company_name = changes.pop("company_name", None)
    _check_status_change(job, changes.get("status"))
    _check_merged_ranges(job, changes)
    company = company_service.find_or_create(session, company_name) if company_name else job.company
    job_fingerprint = fingerprint(
        company_service.company_key(company.name),
        changes.get("title", job.title),
        changes.get("description", job.description),
    )
    _check_not_duplicate(session, job, job_fingerprint)

    for field, value in changes.items():
        setattr(job, field, value)
    job.company = company
    job.fingerprint = job_fingerprint
    fields = sorted(changes | ({"company_name": company_name} if company_name else {}))
    # Field names only: the title and text are the user's.
    audit_service.record_event(
        session,
        "job.updated",
        "Job details updated.",
        entity_type="job",
        entity_id=job.id,
        metadata={"fields": fields},
    )
    session.commit()
    return job


def _check_status_change(job: Job, new_status: str | None) -> None:
    if job.status == "applied" and new_status not in (None, "applied"):
        raise ConflictError(
            "Status change not allowed.",
            field="body.status",
            detail="the job has an application; change or delete the application first",
        )


def _check_merged_ranges(job: Job, changes: dict[str, Any]) -> None:
    # A PATCH of one end of a range must still respect the stored other end.
    merged = {field: changes.get(field, getattr(job, field)) for field in _RANGE_FIELDS}
    try:
        check_job_ranges(SimpleNamespace(**merged))
    except ValueError as error:
        raise FieldValidationError("body", str(error)) from error


def _check_not_duplicate(session: Session, job: Job, job_fingerprint: str) -> None:
    other = repository.get_job_by_fingerprint(session, job_fingerprint)
    if other is not None and other.id != job.id:
        raise ConflictError("Another job already has this company, title and description.")


def delete_job(session: Session, job_id: str) -> None:
    """Remove the job with its sources and scores. An application keeps its job: delete or
    detach that first, so tracked history is never lost by accident."""
    job = get_job(session, job_id)
    if applications_repository.get_by_job(session, job.id) is not None:
        raise ConflictError("This job has an application; delete the application first.")
    audit_service.record_event(
        session,
        "job.deleted",
        "Job deleted.",
        entity_type="job",
        entity_id=job.id,
        metadata={},
    )
    repository.delete(session, job)
    session.commit()


def mark_applied(job: Job) -> None:
    job.status = "applied"


def unmark_applied(job: Job) -> None:
    """Its application was deleted. The status before applying isn't stored; "active"
    (seen, not applied) is the closest true state."""
    if job.status == "applied":
        job.status = "active"


def count_by_status(session: Session) -> dict[str, int]:
    """Every status, zero included, so the dashboard's shape never changes."""
    counts = repository.count_by_status(session)
    return {status: counts.get(status, 0) for status in JOB_STATUSES}
