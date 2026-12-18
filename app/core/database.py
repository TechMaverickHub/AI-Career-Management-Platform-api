"""Engine and sessions: SQLite pragmas or Postgres pooling, request session, health query."""

import logging
from collections.abc import Iterator
from pathlib import Path
from sqlite3 import Connection as SQLiteConnection
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.core.exceptions import AppError
from app.schemas.common import ErrorDetail

logger = logging.getLogger(__name__)

# WAL lets readers proceed while one writer commits; busy_timeout waits for a lock instead of
# failing at once with "database is locked" when the scheduler and the API write together.
_BASE_PRAGMAS = ("PRAGMA journal_mode=WAL", "PRAGMA busy_timeout=5000")


class DatabaseUnavailableError(AppError):
    def __init__(self) -> None:
        super().__init__(
            "DATABASE_UNAVAILABLE",
            "The database is unavailable.",
            status_code=503,
            details=[ErrorDetail(field="database", message="unreachable")],
        )


def create_db_engine(database_url: str, *, enforce_foreign_keys: bool = True) -> Engine:
    """Build an engine for SQLite (local) or Postgres (hosted, task 022)."""
    url = make_url(database_url)
    if url.get_backend_name() == "sqlite":
        return _sqlite_engine(url, enforce_foreign_keys)
    # Neon suspends idle compute and drops its connections: test each one before use and
    # replace it well before Neon's idle timeout.
    return create_engine(url, pool_pre_ping=True, pool_recycle=300)


def _sqlite_engine(url: URL, enforce_foreign_keys: bool) -> Engine:
    """SQLite ignores foreign keys unless each connection turns them on. Migrations turn them
    off: a batch migration drops and recreates tables, and with enforcement on, dropping a
    parent table would cascade-delete its children's rows.
    """
    _ensure_parent_directory(url)
    # FastAPI may use one session from different threadpool threads (one request at a time).
    engine = create_engine(url, connect_args={"check_same_thread": False})
    pragmas = ("PRAGMA foreign_keys=ON", *_BASE_PRAGMAS) if enforce_foreign_keys else _BASE_PRAGMAS

    @event.listens_for(engine, "connect")
    def set_pragmas(dbapi_connection: SQLiteConnection, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            for pragma in pragmas:
                cursor.execute(pragma)
        finally:
            cursor.close()

    return engine


def _ensure_parent_directory(url: URL) -> None:
    if url.database and url.database != ":memory:":
        Path(url.database).parent.mkdir(parents=True, exist_ok=True)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def get_db(request: Request) -> Iterator[Session]:
    """One session per request. Services commit; closing without a commit rolls back."""
    with request.app.state.session_factory() as session:
        yield session


DbSession = Annotated[Session, Depends(get_db)]


def check_database(session: Session) -> None:
    try:
        session.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        # The cause (file path, driver message) goes to the log, never to the client.
        logger.warning("database check failed", exc_info=True)
        raise DatabaseUnavailableError() from exc
