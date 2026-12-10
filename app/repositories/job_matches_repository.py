"""Queries for job match scores."""

from sqlalchemy import ScalarSelect, select
from sqlalchemy.orm import Session

from app.models.job import Job
from app.models.job_match import JobMatchScore


def add(session: Session, row: JobMatchScore) -> None:
    session.add(row)
    session.flush()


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
