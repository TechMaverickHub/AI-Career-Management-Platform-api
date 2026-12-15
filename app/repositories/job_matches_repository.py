"""Queries for job match scores."""

from collections.abc import Sequence

from sqlalchemy import ScalarSelect, select
from sqlalchemy.orm import InstrumentedAttribute, Session

from app.models.job import Job
from app.models.job_match import JobMatchScore


def add(session: Session, row: JobMatchScore) -> None:
    session.add(row)
    session.flush()


def latest_matched_skills(session: Session) -> list[list[str]]:
    """The matched skills of each job's newest score (one list per scored job)."""
    return _latest_per_job(session, JobMatchScore.matched_skills)


def latest_missing_skills(session: Session, job_statuses: Sequence[str]) -> list[list[str]]:
    """The missing skills of the newest score of each job in one of `job_statuses`."""
    return _latest_per_job(session, JobMatchScore.missing_skills, job_statuses)


def _latest_per_job(
    session: Session,
    column: InstrumentedAttribute[list[str]],
    job_statuses: Sequence[str] | None = None,
) -> list[list[str]]:
    query = select(JobMatchScore.job_id, column).order_by(
        JobMatchScore.job_id, JobMatchScore.evaluated_at.desc(), JobMatchScore.id.desc()
    )
    if job_statuses is not None:
        query = query.join(Job, Job.id == JobMatchScore.job_id).where(Job.status.in_(job_statuses))
    latest: dict[str, list[str]] = {}
    for job_id, skills in session.execute(query).all():
        latest.setdefault(job_id, skills)  # rows are newest first per job
    return list(latest.values())


def latest_overall_score() -> ScalarSelect[int]:
    """A correlated subquery: the newest overall score of the job in the enclosing query."""
    return (
        select(JobMatchScore.overall_score)
        .where(JobMatchScore.job_id == Job.id)
        .order_by(JobMatchScore.evaluated_at.desc(), JobMatchScore.id.desc())
        .limit(1)
        .correlate(Job)
        .scalar_subquery()
    )
