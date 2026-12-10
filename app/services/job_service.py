"""Importing, finding and reading jobs.

Deduplication: a job is the same listing if any source saw it at the same normalised URL, or
if its fingerprint (company key, title, description) matches. Re-importing it returns the
existing job, so import is safe to retry.
"""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.base import utc_now
from app.models.job import JOB_STATUSES, MANUAL_SOURCE, Job, JobSource
from app.repositories import jobs_repository as repository
from app.repositories.jobs_repository import JobFilters
from app.schemas.common import PageParams
from app.schemas.jobs import JobImportInput, JobSearchParams
from app.services import audit_service, company_service
from app.utils.deduplication import fingerprint, normalise_url

# Recommendations: jobs still open to apply to, at the "suitable" band or better.
OPEN_JOB_STATUSES = ("new", "active")
RECOMMENDATION_MIN_SCORE = 60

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


def import_job(session: Session, data: JobImportInput) -> tuple[Job, bool]:
    """Store a manually entered job. Returns (job, duplicate)."""
    source_url = normalise_url(data.job_url) if data.job_url else None
    job_fingerprint = fingerprint(
        company_service.company_key(data.company_name), data.title, data.description
    )

    existing = _find_duplicate(session, source_url, job_fingerprint)
    if existing is not None:
        _touch_manual_source(session, existing, source_url)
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


def _touch_manual_source(session: Session, job: Job, source_url: str | None) -> None:
    """Record that the job was seen again: a new manual source, or a later last_seen_at."""
    source = repository.get_source(session, job.id, MANUAL_SOURCE, source_url)
    if source is None:
        repository.add(
            session, JobSource(job=job, source_name=MANUAL_SOURCE, source_url=source_url)
        )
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
