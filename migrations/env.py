"""Alembic environment: the app's settings, models and logging, batch mode for SQLite."""

from alembic import context
from sqlalchemy import text

import app.models  # noqa: F401  (registers every model on Base.metadata)
from app.core.config import get_settings
from app.core.database import create_db_engine
from app.core.logging import configure_logging
from app.models.base import Base

config = context.config
settings = get_settings()
configure_logging(settings.log_level)

# Tests pass their temporary database through attributes; otherwise use the app setting.
database_url: str = config.attributes.get("database_url") or settings.database_url

# SQLite cannot ALTER most things; batch mode recreates the table instead.
MIGRATION_OPTIONS = {
    "target_metadata": Base.metadata,
    "render_as_batch": True,
    "compare_type": True,
}


def run_migrations_offline() -> None:
    context.configure(url=database_url, literal_binds=True, **MIGRATION_OPTIONS)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # Foreign keys off while tables are recreated, then verified once at the end.
    engine = create_db_engine(database_url, enforce_foreign_keys=False)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, **MIGRATION_OPTIONS)
            with context.begin_transaction():
                context.run_migrations()
                violations = connection.execute(text("PRAGMA foreign_key_check")).fetchall()
                if violations:
                    raise RuntimeError(f"Migration left foreign key violations: {violations}")
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
