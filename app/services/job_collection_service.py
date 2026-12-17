"""Collecting jobs from feeds: a run per refresh, deduplicated storage, expiry, archiving.

A refresh starts a run (one at a time) and returns; the collection itself runs after the
response (FastAPI BackgroundTasks) with its own database session. A failing feed does not
stop the others. After a feed collects successfully, its open jobs it no longer lists
expire; open feed jobs no feed has listed for ARCHIVE_AFTER are archived.
"""

import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import ConflictError, NotFoundError
from app.integrations.jobs.base import JobSourceAdapter, JobSourceError
from app.models.base import utc_now
from app.models.job_feed import JobCollectionRun, JobFeed
from app.repositories import job_feeds_repository as repository
from app.repositories import jobs_repository
from app.services import audit_service, job_service

logger = logging.getLogger(__name__)

ARCHIVE_AFTER = timedelta(days=30)
# A run still "running" after this long died with its process.
ABANDONED_AFTER = timedelta(minutes=30)


def start_refresh(session: Session) -> JobCollectionRun:
    cutoff = utc_now() - ABANDONED_AFTER
    for abandoned in repository.abandoned_before(session, cutoff):
        abandoned.status, abandoned.completed_at = "failed", utc_now()
    session.commit()  # kept even if this refresh is refused below
    if repository.running_since(session, cutoff) is not None:
        raise ConflictError("A collection run is already in progress.")
    if not repository.enabled_feeds(session):
        raise ConflictError("Add or enable a job feed first.")
    run = JobCollectionRun()
    repository.add(session, run)
    _record(session, run, "refresh_started", "Job collection started.", {})
    session.commit()
    return run


def run_collection(
    session_factory: sessionmaker[Session],
    sources: Mapping[str, JobSourceAdapter],
    run_id: str,
) -> None:
    """The background part. Never raises: whatever happens is recorded on the run."""
    with session_factory() as session:
        run = repository.get_run(session, run_id)
        if run is None:
            return
        try:
            _collect(session, sources, run)
        except Exception:  # a background task has no caller to report to: record it on the run
            logger.exception("job collection failed", extra={"run_id": run_id})
            session.rollback()
            run.status, run.completed_at = "failed", utc_now()
            session.commit()


def get_run(session: Session, run_id: str) -> JobCollectionRun:
    run = repository.get_run(session, run_id)
    if run is None:
        raise NotFoundError("Collection run")
    return run


def _collect(
    session: Session, sources: Mapping[str, JobSourceAdapter], run: JobCollectionRun
) -> None:
    results = [
        _collect_feed(session, sources[feed.provider], feed, run)
        for feed in repository.enabled_feeds(session)
    ]
    run.feed_results = results
    run.archived = _archive(session)
    succeeded = sum(1 for result in results if result["status"] == "ok")
    run.status = "completed" if succeeded == len(results) else "partial" if succeeded else "failed"
    run.completed_at = utc_now()
    totals = {key: sum(r[key] for r in results) for key in ("fetched", "created", "seen")}
    _record(
        session,
        run,
        "refresh_finished",
        "Job collection finished.",
        {"status": run.status, "expired": run.expired, "archived": run.archived, **totals},
    )
    session.commit()


def _collect_feed(
    session: Session, source: JobSourceAdapter, feed: JobFeed, run: JobCollectionRun
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "feed_id": feed.id,
        "provider": feed.provider,
        "board": feed.board,
        "status": "ok",
        "error": None,
        "fetched": 0,
        "created": 0,
        "seen": 0,
    }
    feed.last_collected_at = utc_now()
    try:
        postings = source.collect(feed.board)
    except JobSourceError as exc:
        feed.last_status, feed.last_error = "failed", exc.kind
        session.commit()
        return {**result, "status": "failed", "error": exc.kind}
    result["fetched"] = len(postings)
    for posting in postings:
        created = job_service.upsert_collected(
            session, posting, feed.company_name, feed.source_name
        )
        result["created" if created else "seen"] += 1
    session.flush()
    run.expired += _expire(session, feed, run)
    feed.last_status, feed.last_error = "ok", None
    session.commit()
    return result


def _expire(session: Session, feed: JobFeed, run: JobCollectionRun) -> int:
    stale = jobs_repository.stale_feed_jobs(session, feed.source_name, run.started_at)
    for job in stale:
        job.status = "expired"
    return len(stale)


def _archive(session: Session) -> int:
    stale = jobs_repository.unrefreshed_feed_jobs(session, utc_now() - ARCHIVE_AFTER)
    for job in stale:
        job.status = "archived"
    return len(stale)


def _record(
    session: Session, run: JobCollectionRun, action: str, summary: str, metadata: dict[str, Any]
) -> None:
    audit_service.record_event(
        session,
        f"jobs.{action}",
        summary,
        entity_type="job_collection_run",
        entity_id=run.id,
        metadata=metadata,
    )
