"""The database's Alembic revision compared with the newest migration in the code."""

from functools import cache
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.orm import Session

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


@cache
def head_revision() -> str | None:
    """The newest migration shipped with this code; it cannot change while the process runs."""
    return ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()


def current_revision(session: Session) -> str | None:
    return MigrationContext.configure(session.connection()).get_current_revision()


def upgrade_to_head(database_url: str) -> None:
    """Migrate another database (copy-database's target, task 022) the way the CLI would."""
    config = Config(str(ALEMBIC_INI))
    config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
