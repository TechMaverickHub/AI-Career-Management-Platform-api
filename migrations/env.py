"""Alembic environment: the app's settings, models and logging, batch mode for SQLite.

Batch mode is a no-op on Postgres (task 022): Alembic issues plain ALTER statements there.
"""

from alembic import context
from sqlalchemy import Connection, text

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.config import get_settings
from app.core.database import create_db_engine
from app.core.logging import configure_logging
from app.models.base import Base, UTCDateTime

config = context.config


def _database_url() -> str:
    """Tests pass their temporary database in; otherwise use the app settings (and .env)."""
    if url := config.attributes.get("database_url"):
        return url
    settings = get_settings()
    configure_logging(settings.log_level)
    return settings.database_url


database_url = _database_url()


def render_item(type_: str, obj: object, autogen_context: object) -> str | bool:
    """Write app column types as their storage type, so migrations never import app code."""
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime()"
    return False


# SQLite cannot ALTER most things; batch mode recreates the table instead.
MIGRATION_OPTIONS = {
    "target_metadata": Base.metadata,
    "render_as_batch": True,
    "compare_type": True,
    "render_item": render_item,
}


def run_migrations_offline() -> None:
    context.configure(url=database_url, literal_binds=True, **MIGRATION_OPTIONS)
    with context.begin_transaction():
        context.run_migrations()


def _check_sqlite_foreign_keys(connection: Connection) -> None:
    """SQLite migrates with foreign keys off, so check them once at the end. Postgres keeps
    them on throughout and needs no check."""
    if connection.dialect.name != "sqlite":
        return
    violations = connection.execute(text("PRAGMA foreign_key_check")).fetchall()
    if violations:
        raise RuntimeError(f"Migration left foreign key violations: {violations}")


def run_migrations_online() -> None:
    # Foreign keys off while tables are recreated, then verified once at the end.
    engine = create_db_engine(database_url, enforce_foreign_keys=False)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, **MIGRATION_OPTIONS)
            with context.begin_transaction():
                context.run_migrations()
                _check_sqlite_foreign_keys(connection)
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
