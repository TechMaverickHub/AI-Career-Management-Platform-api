"""copy-database (task 022): every table, types intact, verified, refused when unsafe.

With TEST_POSTGRES_URL set, `database_url` is Postgres, so these cover SQLite -> Postgres (into
Neon) and Postgres -> SQLite (the hosted backup).
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli import main
from app.core.database import create_db_engine, create_session_factory
from app.models.agent import AgentRun
from app.models.auth import User
from app.models.skill import Skill
from app.services import auth_service
from app.services.database_copy_service import DatabaseCopyError, copy_database
from tests.conftest import alembic_config, make_settings, sqlite_url

STARTED = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)


def _migrated_sqlite(path: Path) -> str:
    url = sqlite_url(path)
    command.upgrade(alembic_config(url), "head")
    return url


def _seed(url: str) -> None:
    """Rows that exercise the risky conversions: UTC datetimes, JSON, booleans, and a row
    pointing at a later row of its own table."""
    engine = create_db_engine(url)
    try:
        with create_session_factory(engine)() as session:
            auth_service.create_user(session, "owner", "correct horse battery")
            resumed = AgentRun(agent_name="assistant", workflow_name="chat", started_at=STARTED)
            first = AgentRun(agent_name="assistant", workflow_name="chat", started_at=STARTED)
            session.add_all([resumed, first])
            session.flush()
            resumed.resumed_from_run_id = first.id
            session.add(Skill(name="Python", name_key="python", verification_status="verified"))
            session.commit()
    finally:
        engine.dispose()


def _read(url: str) -> tuple[list[str], list[tuple], list[str]]:
    engine = create_db_engine(url)
    try:
        with Session(engine) as session:
            users = list(session.scalars(select(User.username)))
            runs = sorted(
                (run.started_at, run.resumed_from_run_id is not None)
                for run in session.scalars(select(AgentRun))
            )
            skills = list(session.scalars(select(Skill.verification_status)))
            return users, runs, skills
    finally:
        engine.dispose()


def test_copy_from_the_app_database_to_a_new_file(database_url: str, tmp_path: Path) -> None:
    _seed(database_url)
    target = sqlite_url(tmp_path / "backup.db")  # not migrated yet: the copy does it

    result = copy_database(database_url, target)

    assert result.rows["users"] == 1 and result.rows["agent_runs"] == 2
    assert _read(target) == _read(database_url)
    assert _read(target)[1] == [(STARTED, False), (STARTED, True)]


def test_copy_into_the_app_database(database_url: str, tmp_path: Path) -> None:
    source = _migrated_sqlite(tmp_path / "local.db")
    _seed(source)

    result = copy_database(source, database_url)

    assert result.total >= 4
    assert _read(database_url) == _read(source)


def test_a_target_with_data_is_refused_and_left_alone(database_url: str, tmp_path: Path) -> None:
    source = _migrated_sqlite(tmp_path / "local.db")
    _seed(source)
    _seed(database_url)

    with pytest.raises(DatabaseCopyError, match="already holds data"):
        copy_database(source, database_url)
    assert len(_read(database_url)[1]) == 2


def test_a_source_behind_the_latest_migration_is_refused(tmp_path: Path) -> None:
    source = sqlite_url(tmp_path / "old.db")
    command.upgrade(alembic_config(source), "0002")

    with pytest.raises(DatabaseCopyError, match="not at the latest migration"):
        copy_database(source, sqlite_url(tmp_path / "target.db"))


def test_copying_a_database_onto_itself_is_refused(database_url: str) -> None:
    with pytest.raises(DatabaseCopyError, match="same database"):
        copy_database(database_url, database_url)


def test_the_cli_prompts_for_the_target_and_reports_counts(
    database_url: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _seed(database_url)
    target = sqlite_url(tmp_path / "backup.db")
    prompts: list[str] = []

    def answer(prompt: str) -> str:
        prompts.append(prompt)
        return f"  {target}  "

    code = main(["copy-database"], make_settings(database_url=database_url), answer)

    assert code == 0 and prompts == ["Target database URL: "]
    out = capsys.readouterr().out
    assert "users: 1" in out and "counts verified" in out


def test_the_cli_reports_a_refusal(database_url: str, capsys: pytest.CaptureFixture[str]) -> None:
    settings = make_settings(database_url=database_url)

    assert main(["copy-database"], settings, lambda _prompt: database_url) == 1
    assert "same database" in capsys.readouterr().err
