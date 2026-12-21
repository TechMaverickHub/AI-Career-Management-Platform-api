"""Queries for jobs, their sources and companies."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, selectinload

from app.models.company import Company
from app.models.job import MANUAL_SOURCE, Job, JobSource
from app.repositories import job_matches_repository

# Jobs still open to apply to.
OPEN_STATUSES = ("new", "active")

# Sort keys the API accepts, mapped to columns. Title sorts case-insensitively; jobs without
# a publication date go last in both directions.
_SORT_COLUMNS = {
    "collected_at": Job.collected_at,
    "published_at": Job.published_at,
    "title": func.lower(Job.title),
    # Unscored jobs go last, like jobs without a publication date.
    "match_score": job_matches_repository.latest_overall_score(),
}


@dataclass(frozen=True)
class JobFilters:
    q: str | None = None
    company: str | None = None
    location: str | None = None
    status: str | None = None
    min_score: int | None = None  # on the latest score; unscored jobs are left out
    statuses: tuple[str, ...] = ()  # any of these; empty means no restriction


def add(session: Session, row: Job | JobSource) -> None:
    session.add(row)
    session.flush()


def delete(session: Session, job: Job) -> None:
    session.delete(job)
    session.flush()


def get_job(session: Session, job_id: str) -> Job | None:
    return session.scalar(select(Job).where(Job.id == job_id).options(selectinload(Job.sources)))


def get_job_by_fingerprint(session: Session, fingerprint: str) -> Job | None:
    return session.scalar(select(Job).where(Job.fingerprint == fingerprint))


def get_job_by_source_url(session: Session, source_url: str) -> Job | None:
    """The job any source (manual or collected) saw at this normalised URL."""
    return session.scalar(
        select(Job).join(JobSource).where(JobSource.source_url == source_url).limit(1)
    )


def get_source(
    session: Session, job_id: str, source_name: str, url: str | None
) -> JobSource | None:
    url_match = JobSource.source_url.is_(None) if url is None else JobSource.source_url == url
    return session.scalar(
        select(JobSource)
        .where(JobSource.job_id == job_id, JobSource.source_name == source_name, url_match)
        .limit(1)
    )


def _filtered(filters: JobFilters) -> Select[tuple[Job]]:
    # icontains(autoescape=True) binds the value and escapes % and _, so user input is literal.
    query = select(Job).join(Job.company)
    if filters.q:
        query = query.where(
            Job.title.icontains(filters.q, autoescape=True)
            | Job.description.icontains(filters.q, autoescape=True)
        )
    if filters.company:
        query = query.where(Company.name.icontains(filters.company, autoescape=True))
    if filters.location:
        query = query.where(Job.location.icontains(filters.location, autoescape=True))
    if filters.status:
        query = query.where(Job.status == filters.status)
    if filters.statuses:
        query = query.where(Job.status.in_(filters.statuses))
    if filters.min_score is not None:
        query = query.where(job_matches_repository.latest_overall_score() >= filters.min_score)
    return query


def search_jobs(
    session: Session, filters: JobFilters, sort: str, offset: int, limit: int
) -> Sequence[Job]:
    column = _SORT_COLUMNS[sort.removeprefix("-")]
    order = column.desc() if sort.startswith("-") else column.asc()
    query = (
        _filtered(filters)
        .order_by(order.nulls_last(), Job.id)  # id breaks ties, so pages never overlap
        .offset(offset)
        .limit(limit)
    )
    return session.scalars(query).all()


def count_jobs(session: Session, filters: JobFilters) -> int:
    return session.scalar(select(func.count()).select_from(_filtered(filters).subquery())) or 0


def count_by_status(session: Session) -> dict[str, int]:
    rows = session.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    return {status: count for status, count in rows}


def stale_feed_jobs(session: Session, source_name: str, seen_before: datetime) -> Sequence[Job]:
    """Open jobs this feed lists that it did not list since `seen_before`, and that no other
    feed has listed since then (manual sources don't count: they are never refreshed)."""
    fresh_elsewhere = select(JobSource.job_id).where(
        JobSource.source_name != source_name,
        JobSource.source_name != MANUAL_SOURCE,
        JobSource.last_seen_at >= seen_before,
    )
    return session.scalars(
        select(Job)
        .join(JobSource, JobSource.job_id == Job.id)
        .where(
            JobSource.source_name == source_name,
            JobSource.last_seen_at < seen_before,
            Job.status.in_(OPEN_STATUSES),
            Job.id.not_in(fresh_elsewhere),
        )
        .distinct()
    ).all()


def unrefreshed_feed_jobs(session: Session, seen_before: datetime) -> Sequence[Job]:
    """Open jobs from feeds that no feed has listed since `seen_before`."""
    feed_seen = (
        select(JobSource.job_id, func.max(JobSource.last_seen_at).label("last_seen"))
        .where(JobSource.source_name != MANUAL_SOURCE)
        .group_by(JobSource.job_id)
        .subquery()
    )
    return session.scalars(
        select(Job)
        .join(feed_seen, feed_seen.c.job_id == Job.id)
        .where(feed_seen.c.last_seen < seen_before, Job.status.in_(OPEN_STATUSES))
    ).all()


def open_jobs(session: Session) -> Sequence[Job]:
    return session.scalars(select(Job).where(Job.status.in_(OPEN_STATUSES))).all()
