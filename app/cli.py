"""Operator commands.

- `uv run python -m app.cli create-user --username <name>`
- `uv run python -m app.cli <job>`: a scheduled job from `app/workflows/jobs.py`
  (`send-reminders`, `collect-jobs`, `telegram-deliver`, `telegram-poll`, `github-sync`,
  `backup`). Windows Task Scheduler runs them (scripts/register-scheduled-tasks.ps1); each is
  safe to rerun.
- `uv run python -m app.cli copy-database`: copy every table from DATABASE_URL into another
  database (task 022), e.g. local SQLite into Neon, or Neon into a local backup file.
"""

import argparse
import getpass
import sys
from collections.abc import Callable, Sequence

from pydantic import ValidationError

from app.core.config import Settings, get_settings, normalize_database_url
from app.core.database import create_db_engine, create_session_factory
from app.schemas.auth import CreateUserInput
from app.services import auth_service
from app.services.auth_service import UserAlreadyExistsError
from app.services.database_copy_service import DatabaseCopyError, copy_database
from app.workflows.jobs import JOBS, run_job

PasswordReader = Callable[[str], str]


def create_user(username: str, settings: Settings, read_password: PasswordReader) -> int:
    # getpass, never an argument: arguments end up in shell history and process lists.
    password = read_password("Password: ")
    if read_password("Repeat password: ") != password:
        print("Passwords do not match.", file=sys.stderr)
        return 1
    try:
        user_input = CreateUserInput(username=username, password=password)
    except ValidationError as exc:
        for error in exc.errors():
            print(f"{error['loc'][0]}: {error['msg']}", file=sys.stderr)
        return 1

    engine = create_db_engine(settings.database_url)
    try:
        with create_session_factory(engine)() as session:
            user = auth_service.create_user(session, user_input.username, user_input.password)
    except UserAlreadyExistsError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(f"Created user {user.username}.")
    return 0


def copy_to(settings: Settings, read_secret: PasswordReader) -> int:
    # Prompted, never an argument: a Postgres URL carries its password.
    target = normalize_database_url(read_secret("Target database URL: ").strip())
    if not target:
        print("No target given.", file=sys.stderr)
        return 1
    try:
        result = copy_database(settings.database_url, target)
    except DatabaseCopyError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    for table, rows in result.rows.items():
        print(f"{table}: {rows}")
    print(f"Copied {result.total} rows in {len(result.rows)} tables; counts verified.")
    return 0


def main(
    argv: Sequence[str] | None = None,
    settings: Settings | None = None,
    read_password: PasswordReader = getpass.getpass,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create-user", help="Create the single local user")
    create.add_argument("--username", required=True)
    commands.add_parser(
        "copy-database", help="Copy every table from DATABASE_URL into another, empty database"
    )
    for name, job in JOBS.items():
        commands.add_parser(name, help=job.help)
    args = parser.parse_args(argv)

    settings = settings or get_settings()
    if args.command in JOBS:
        return run_job(args.command, settings)
    if args.command == "copy-database":
        return copy_to(settings, read_password)
    return create_user(args.username, settings, read_password)


if __name__ == "__main__":
    sys.exit(main())
