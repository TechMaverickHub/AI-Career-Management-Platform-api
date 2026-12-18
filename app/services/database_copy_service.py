"""Copy every table from one database into another (task 022).

Moves the local SQLite data into Neon, and copies Neon back into a local SQLite file as the
hosted database's backup. Rows go through the app's own table definitions, so UTC datetimes,
JSON and booleans convert exactly as the app reads and writes them. The target is migrated to
head first and must be empty; everything is written in one transaction and the row counts are
compared before it commits, so a failed copy leaves the target empty.
"""

from dataclasses import dataclass

from sqlalchemy import Connection, Engine, Table, func, select, update
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (registers every table on Base.metadata)
from app.core.database import create_db_engine
from app.core.exceptions import AppError
from app.core.migrations import current_revision, head_revision, upgrade_to_head
from app.models.base import Base


class DatabaseCopyError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__("DATABASE_COPY_FAILED", message, 500)


@dataclass(frozen=True)
class CopyResult:
    rows: dict[str, int]  # table name -> rows copied

    @property
    def total(self) -> int:
        return sum(self.rows.values())


def copy_database(source_url: str, target_url: str) -> CopyResult:
    if source_url == target_url:
        raise DatabaseCopyError("The source and the target are the same database.")
    source = create_db_engine(source_url)
    target = create_db_engine(target_url)
    try:
        _require_head(source)
        upgrade_to_head(target_url)
        _require_empty(target)
        with source.connect() as reader, target.begin() as writer:
            return CopyResult({t.name: _copy_table(reader, writer, t) for t in _tables()})
    finally:
        source.dispose()
        target.dispose()


def _tables() -> list[Table]:
    return list(Base.metadata.sorted_tables)  # parents before children


def _require_head(source: Engine) -> None:
    with Session(source) as session:
        if current_revision(session) != head_revision():
            raise DatabaseCopyError(
                "The source database is not at the latest migration: run "
                "`uv run alembic upgrade head` on it first."
            )


def _require_empty(target: Engine) -> None:
    with target.connect() as connection:
        filled = [t.name for t in _tables() if _count(connection, t)]
    if filled:
        raise DatabaseCopyError(f"The target already holds data (in {', '.join(filled)}).")


def _copy_table(reader: Connection, writer: Connection, table: Table) -> int:
    rows = [dict(row) for row in reader.execute(select(table)).mappings()]
    if rows:
        _insert(writer, table, rows)
    copied = _count(writer, table)
    if copied != len(rows):
        raise DatabaseCopyError(f"{table.name}: {len(rows)} rows read, {copied} written.")
    return copied


def _insert(writer: Connection, table: Table, rows: list[dict]) -> None:
    """Postgres checks a foreign key on every inserted row, so a row pointing at a later row
    of its own table (agent_runs.resumed_from_run_id) is inserted without it, then set."""
    own = [fk.parent.name for fk in table.foreign_keys if fk.column.table is table]
    writer.execute(table.insert(), [{**row, **dict.fromkeys(own, None)} for row in rows])
    key = table.c.id
    for row in rows:
        links = {name: row[name] for name in own if row[name] is not None}
        if links:
            writer.execute(update(table).where(key == row["id"]).values(**links))


def _count(connection: Connection, table: Table) -> int:
    return connection.scalar(select(func.count()).select_from(table)) or 0
