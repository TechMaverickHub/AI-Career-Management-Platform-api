"""Scheduled jobs through the CLI: audited, exit codes, offline behaviour. No network."""

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli import main
from app.core.config import Settings
from app.integrations.jobs.base import CollectedJob, JobSourceError
from app.models.audit import AuditEvent
from app.models.job import Job
from app.models.job_feed import JobFeed
from app.workflows import jobs as jobs_module
from app.workflows.jobs import JOBS
from tests.conftest import make_settings
from tests.fakes import FakeJobSource


def _events(session: Session, event_type: str) -> list[dict]:
    session.expire_all()
    rows = session.scalars(select(AuditEvent).where(AuditEvent.event_type == event_type)).all()
    return [row.event_metadata for row in rows]


@pytest.fixture
def sources(monkeypatch: pytest.MonkeyPatch) -> dict[str, FakeJobSource]:
    fakes = {"greenhouse": FakeJobSource("greenhouse"), "lever": FakeJobSource("lever")}
    monkeypatch.setattr(jobs_module, "build_job_sources", lambda: fakes)
    return fakes


def test_every_job_is_a_command() -> None:
    assert set(JOBS) == {
        "send-reminders",
        "collect-jobs",
        "telegram-deliver",
        "telegram-poll",
        "github-sync",
        "backup",
    }


def test_a_completed_job_is_audited(
    settings: Settings, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["send-reminders"], settings) == 0

    assert "Reminders added: 0 follow-up, 0 interview." in capsys.readouterr().out
    [event] = _events(db_session, "job.completed")
    assert event["job"] == "send-reminders" and event["duration_ms"] >= 0


@pytest.mark.parametrize("job", ["telegram-deliver", "telegram-poll", "github-sync"])
def test_unconfigured_integrations_fail_cleanly(
    settings: Settings, db_session: Session, capsys: pytest.CaptureFixture[str], job: str
) -> None:
    assert main([job], settings) == 1

    assert "not configured" in capsys.readouterr().err
    [event] = _events(db_session, "job.failed")
    assert (event["job"], event["code"]) == (job, "CONFLICT")


def test_collect_jobs(
    settings: Settings, db_session: Session, sources: dict[str, FakeJobSource]
) -> None:
    db_session.add(JobFeed(provider="greenhouse", board="acme", company_name="Acme"))
    db_session.commit()
    sources["greenhouse"].boards["acme"] = [
        CollectedJob("AI Engineer", "Python and RAG.", "https://boards.greenhouse.io/acme/jobs/1")
    ]

    assert main(["collect-jobs"], settings) == 0

    assert [job.title for job in db_session.scalars(select(Job))] == ["AI Engineer"]


def test_collect_jobs_offline_fails_and_is_retried_next_run(
    settings: Settings, db_session: Session, sources: dict[str, FakeJobSource]
) -> None:
    db_session.add(JobFeed(provider="greenhouse", board="acme", company_name="Acme"))
    db_session.commit()
    sources["greenhouse"].boards["acme"] = JobSourceError("unavailable", "offline")

    offline = main(["collect-jobs"], settings)
    sources["greenhouse"].boards["acme"] = []
    online = main(["collect-jobs"], settings)

    assert (offline, online) == (1, 0)
    failed = _events(db_session, "job.failed")
    assert [(e["job"], e["code"]) for e in failed] == [("collect-jobs", "INTEGRATION_ERROR")]


def test_collect_jobs_without_feeds_fails(settings: Settings, db_session: Session) -> None:
    assert main(["collect-jobs"], settings) == 1
    assert _events(db_session, "job.failed")[0]["code"] == "CONFLICT"


def test_backup_job(settings: Settings, db_session: Session, tmp_path: Path) -> None:
    if not settings.database_url.startswith("sqlite"):
        pytest.skip("the backup job copies a SQLite file; Postgres is backed up by copy-database")
    backup_dir = tmp_path / "backups"
    custom = make_settings(
        database_url=settings.database_url, backup_dir=str(backup_dir), backup_keep=2
    )

    codes = [main(["backup"], custom) for _ in range(3)]

    assert codes == [0, 0, 0]
    created = _events(db_session, "backup.created")
    assert len(created) == 3 and created[0]["file"].startswith("career-")
    assert len(list(backup_dir.glob("career-*.db"))) <= 2


def test_an_unexpected_error_is_recorded(
    settings: Settings,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def boom(_ctx: object) -> str:
        raise RuntimeError("secret detail")

    monkeypatch.setitem(JOBS, "send-reminders", jobs_module.Job("x", boom))

    assert main(["send-reminders"], settings) == 1

    assert "secret detail" not in capsys.readouterr().err
    assert _events(db_session, "job.failed")[0]["code"] == "INTERNAL_ERROR"
