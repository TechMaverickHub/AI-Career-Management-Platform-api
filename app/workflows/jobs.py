"""Scheduled jobs (task 020): one table, one runner.

Windows Task Scheduler runs `uv run python -m app.cli <job>` (see
scripts/register-scheduled-tasks.ps1). Every job is idempotent, so a failed run is retried by
the next scheduled one; nothing loops. Each run gets its own session, is timed and audited
(`job.completed` / `job.failed`, ids and counts only) and exits 0 or 1.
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


def run_job(name: str, settings: Settings) -> int:
    engine = create_db_engine(settings.database_url)
    factory = create_session_factory(engine)
    started = time.monotonic()
    try:
        code = _run(name, settings, factory)
        _record(factory, name, started, code)
    finally:
        engine.dispose()
    return 0 if code is None else 1


def _run(name: str, settings: Settings, factory: sessionmaker[Session]) -> str | None:
    """None on success, else the error code. Prints the outcome for the scheduler's log."""
    try:
        with factory() as session:
            summary = JOBS[name].run(JobContext(settings, session, factory))
    except AppError as exc:
        print(exc.message, file=sys.stderr)
        return exc.code
    except Exception:  # the process boundary: log it, record it, exit non-zero
        logger.exception("scheduled job failed", extra={"job": name})
        print("The job failed unexpectedly; see the log.", file=sys.stderr)
        return "INTERNAL_ERROR"
    print(summary)
    return None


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
