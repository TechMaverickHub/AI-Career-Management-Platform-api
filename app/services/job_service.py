"""Importing, finding and reading jobs.

Deduplication: a job is the same listing if any source saw it at the same normalised URL, or
if its fingerprint (company key, title, description) matches. Re-importing it returns the
existing job, so import is safe to retry.
"""

from collections.abc import Sequence

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.models.base import utc_now
from app.models.company import Company
from app.models.job import JOB_STATUSES, MANUAL_SOURCE, Job, JobSource
from app.repositories import jobs_repository as repository
from app.repositories.jobs_repository import JobFilters
from app.schemas.jobs import JobImportInput, JobSearchParams
from app.services import audit_service
from app.utils.deduplication import fingerprint, normalise_text, normalise_url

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
    company_key = normalise_text(data.company_name)
    job_fingerprint = fingerprint(company_key, data.title, data.description)

    existing = _find_duplicate(session, source_url, job_fingerprint)
    if existing is not None:
        _touch_manual_source(session, existing, source_url)
        session.commit()
        return existing, True

    job = Job(
        company=_company_for(session, data, company_key),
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


def _company_for(session: Session, data: JobImportInput, company_key: str) -> Company:
    """The company with this name key; created if new. Fills missing details, never overwrites."""
    company = repository.get_company_by_key(session, company_key)
    if company is None:
        company = Company(name=data.company_name, name_key=company_key)
        repository.add(session, company)
    company.website = company.website or data.company_website
    company.industry = company.industry or data.company_industry
    return company


def search_jobs(session: Session, params: JobSearchParams) -> tuple[Sequence[Job], int]:
    filters = JobFilters(
        q=params.q, company=params.company, location=params.location, status=params.status
    )
    jobs = repository.search_jobs(session, filters, params.sort, params.offset, params.page_size)
    return jobs, repository.count_jobs(session, filters)


def get_job(session: Session, job_id: str) -> Job:
    job = repository.get_job(session, job_id)
    if job is None:
        raise NotFoundError("Job")
    return job


def count_by_status(session: Session) -> dict[str, int]:
    """Every status, zero included, so the dashboard's shape never changes."""
    counts = repository.count_by_status(session)
    return {status: counts.get(status, 0) for status in JOB_STATUSES}
