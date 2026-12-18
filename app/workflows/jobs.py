"""Scheduled jobs (task 020): one table, one runner, two triggers.

Locally, Windows Task Scheduler runs `uv run python -m app.cli <job>` (see
scripts/register-scheduled-tasks.ps1). Hosted (task 022), GitHub Actions calls
`POST /api/v1/scheduled-jobs/{job}/run`. Both go through `execute_job`. Every job is
idempotent, so a failed run is retried by the next scheduled one; nothing loops. Each run gets
its own session, is timed and audited (`job.completed` / `job.failed`, ids and counts only).
"""

import logging
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.core.database import create_db_engine, create_session_factory
from app.core.exceptions import AppError, IntegrationError
from app.integrations.github.client import build_github
from app.integrations.jobs.registry import build_job_sources
from app.integrations.telegram.client import build_telegram
from app.models.base import utc_now
from app.schemas.common import ErrorDetail
from app.services import (
    audit_service,
    backup_service,
    job_collection_service,
    reminder_service,
    sync_service,
    telegram_service,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class JobContext:
    settings: Settings
    session: Session
    session_factory: sessionmaker[Session]


@dataclass(frozen=True)
class Job:
    help: str
    run: Callable[[JobContext], str]  # returns a one-line summary


def _send_reminders(ctx: JobContext) -> str:
    counts = reminder_service.generate_reminders(ctx.session)
    return (
        f"Reminders added: {counts.follow_up_due} follow-up, {counts.interview_upcoming} interview."
    )


def _collect_jobs(ctx: JobContext) -> str:
    run = job_collection_service.start_refresh(ctx.session)
    job_collection_service.run_collection(ctx.session_factory, build_job_sources(), run.id)
    ctx.session.refresh(run)
    if run.status == "failed":
        errors = [result["error"] for result in run.feed_results if result.get("error")]
        raise IntegrationError("job_sources", errors[0] if errors else "unavailable")
    created = sum(result["created"] for result in run.feed_results)
    return (
        f"Collection {run.status}: {created} new, {run.expired} expired, {run.archived} archived."
    )


def _telegram_deliver(ctx: JobContext) -> str:
    delivery = telegram_service.deliver_reminders(ctx.session, build_telegram(ctx.settings))
    return f"Digest sent: {delivery.sent} ({delivery.notifications} reminders)."


def _telegram_poll(ctx: JobContext) -> str:
    result = telegram_service.poll(ctx.session, build_telegram(ctx.settings))
    return f"Messages: {result.received} received, {result.accepted} accepted."


def _github_sync(ctx: JobContext) -> str:
    link = build_github(ctx.settings)
    pushed = sync_service.push(ctx.session, link)
    pulled = sync_service.pull(ctx.session, link)
    return (
        f"Pushed {pushed.pushed}, unchanged {pushed.unchanged}, conflicts {pushed.conflicts}, "
        f"failed {pushed.failed}; decisions applied {pulled.applied}, failed {pulled.failed}."
    )


def _backup(ctx: JobContext) -> str:
    settings = ctx.settings
    result = backup_service.create_backup(
        settings.database_url, settings.backup_dir, settings.backup_keep, utc_now()
    )
    audit_service.record_event(
        ctx.session,
        "backup.created",
        "Database backup created and verified.",
        metadata={
            "file": result.path.name,
            "size_bytes": result.size_bytes,
            "removed": result.removed,
        },
    )
    ctx.session.commit()
    return f"Backup {result.path.name} ({result.size_bytes} bytes); {result.removed} old removed."


JOBS: dict[str, Job] = {
    "send-reminders": Job("Add due follow-up and interview reminders", _send_reminders),
    "collect-jobs": Job("Collect jobs from the enabled feeds", _collect_jobs),
    "telegram-deliver": Job("Send the reminder digest to Telegram", _telegram_deliver),
    "telegram-poll": Job("Handle new Telegram commands", _telegram_poll),
    "github-sync": Job("Push sanitized records, pull decisions", _github_sync),
    "backup": Job("Back up and verify the database", _backup),
}


@dataclass(frozen=True)
class JobOutcome:
    message: str  # the one-line summary, or the error message
    error_code: str | None = None  # None on success


class JobFailedError(AppError):
    def __init__(self, name: str, outcome: JobOutcome) -> None:
        super().__init__(
            "JOB_FAILED",
            outcome.message,
            status_code=500,
            details=[ErrorDetail(field=name, message=outcome.error_code or "INTERNAL_ERROR")],
        )


def execute_job(name: str, settings: Settings, factory: sessionmaker[Session]) -> JobOutcome:
    started = time.monotonic()
    outcome = _run(name, settings, factory)
    _record(factory, name, started, outcome.error_code)
    return outcome


def run_job(name: str, settings: Settings) -> int:
    """The CLI trigger: its own engine, the outcome printed for the scheduler's log."""
    engine = create_db_engine(settings.database_url)
    try:
        outcome = execute_job(name, settings, create_session_factory(engine))
    finally:
        engine.dispose()
    print(outcome.message, file=sys.stderr if outcome.error_code else sys.stdout)
    return 0 if outcome.error_code is None else 1


def _run(name: str, settings: Settings, factory: sessionmaker[Session]) -> JobOutcome:
    try:
        with factory() as session:
            summary = JOBS[name].run(JobContext(settings, session, factory))
    except AppError as exc:
        return JobOutcome(exc.message, exc.code)
    except Exception:  # the trigger boundary: log it, record it, report a failure
        logger.exception("scheduled job failed", extra={"job": name})
        return JobOutcome("The job failed unexpectedly; see the log.", "INTERNAL_ERROR")
    return JobOutcome(summary)


def _record(factory: sessionmaker[Session], name: str, started: float, code: str | None) -> None:
    duration_ms = round((time.monotonic() - started) * 1000)
    with factory() as session:
        if code is None:
            metadata = {"job": name, "duration_ms": duration_ms}
            audit_service.record_event(
                session, "job.completed", "Job completed.", metadata=metadata
            )
        else:
            metadata = {"job": name, "code": code, "duration_ms": duration_ms}
            audit_service.record_event(session, "job.failed", "Job failed.", metadata=metadata)
        session.commit()
