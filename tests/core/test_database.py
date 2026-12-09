from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import Column, Engine, Integer, MetaData, Table, insert, select, text
from sqlalchemy.exc import StatementError

from app.core.database import create_db_engine
from app.models.base import UTCDateTime
from tests.conftest import sqlite_url

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Engine]:
    engine = create_db_engine(sqlite_url(tmp_path / "nested" / "dir" / "db.sqlite"))
    yield engine
    engine.dispose()


@pytest.fixture
def events(engine: Engine) -> Table:
    # A throwaway table: the real schema only ever comes from migrations.
    table = Table(
        "events", MetaData(), Column("id", Integer, primary_key=True), Column("at", UTCDateTime)
    )
    table.metadata.create_all(engine)
    return table


def _pragma(engine: Engine, name: str) -> object:
    with engine.connect() as connection:
        return connection.execute(text(f"PRAGMA {name}")).scalar()


def test_engine_creates_the_parent_directory(tmp_path: Path, engine: Engine) -> None:
    with engine.connect():
        pass

    assert (tmp_path / "nested" / "dir" / "db.sqlite").exists()


def test_every_connection_enforces_foreign_keys_with_wal_and_busy_timeout(
    engine: Engine,
) -> None:
    assert _pragma(engine, "foreign_keys") == 1
    assert _pragma(engine, "journal_mode") == "wal"
    assert _pragma(engine, "busy_timeout") == 5000


def test_migration_engines_leave_foreign_keys_off(tmp_path: Path) -> None:
    engine = create_db_engine(sqlite_url(tmp_path / "db.sqlite"), enforce_foreign_keys=False)

    assert _pragma(engine, "foreign_keys") == 0
    engine.dispose()


def test_utc_datetime_round_trips_as_the_same_aware_utc_instant(
    engine: Engine, events: Table
) -> None:
    local = datetime(2026, 12, 9, 9, 30, tzinfo=IST)
    with engine.begin() as connection:
        connection.execute(insert(events).values(id=1, at=local))
        stored = connection.execute(select(events.c.at)).scalar_one()

    assert stored == local
    assert stored.tzinfo is UTC
    assert stored.hour == 4


def test_utc_datetime_rejects_naive_values(engine: Engine, events: Table) -> None:
    with engine.begin() as connection, pytest.raises(StatementError, match="Naive datetime"):
        connection.execute(insert(events).values(id=1, at=datetime(2026, 12, 9, 9, 30)))
