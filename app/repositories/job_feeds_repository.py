"""Queries for job feeds and collection runs."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.job_feed import JobCollectionRun, JobFeed


def add(session: Session, row: JobFeed | JobCollectionRun) -> None:
    session.add(row)
    session.flush()


def get_feed(session: Session, feed_id: str) -> JobFeed | None:
    return session.get(JobFeed, feed_id)


def find_feed(session: Session, provider: str, board: str) -> JobFeed | None:
    return session.scalar(
        select(JobFeed).where(JobFeed.provider == provider, JobFeed.board == board)
    )


def all_feeds(session: Session) -> Sequence[JobFeed]:
    return session.scalars(select(JobFeed).order_by(JobFeed.company_name, JobFeed.board)).all()


def enabled_feeds(session: Session) -> Sequence[JobFeed]:
    return session.scalars(
        select(JobFeed).where(JobFeed.enabled.is_(True)).order_by(JobFeed.company_name)
    ).all()


def delete_feed(session: Session, feed: JobFeed) -> None:
    session.delete(feed)


def get_run(session: Session, run_id: str) -> JobCollectionRun | None:
    return session.get(JobCollectionRun, run_id)


def running_since(session: Session, since: datetime) -> JobCollectionRun | None:
    """A run still collecting that started after `since` (older ones count as abandoned)."""
    return session.scalar(
        select(JobCollectionRun).where(
            JobCollectionRun.status == "running", JobCollectionRun.started_at >= since
        )
    )


def abandoned_before(session: Session, before: datetime) -> Sequence[JobCollectionRun]:
    return session.scalars(
        select(JobCollectionRun).where(
            JobCollectionRun.status == "running", JobCollectionRun.started_at < before
        )
    ).all()
