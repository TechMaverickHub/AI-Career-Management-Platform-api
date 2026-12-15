"""Operator commands.

- `uv run python -m app.cli create-user --username <name>`
- `uv run python -m app.cli send-reminders`: follow-ups due and interviews in the next 24 hours,
  as in-app notifications. Safe to rerun; schedule it (task 020) or run it by hand.
- `uv run python -m app.cli telegram-deliver`: send the reminder digest to Telegram (017).
- `uv run python -m app.cli telegram-poll`: handle new Telegram commands (017).
- `uv run python -m app.cli github-sync`: push sanitized records, then pull decisions (018).
"""

import argparse
import getpass
import sys
from collections.abc import Callable, Sequence

from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.core.database import create_db_engine, create_session_factory
from app.core.exceptions import AppError
from app.integrations.github.client import build_github
from app.integrations.telegram.client import build_telegram
from app.schemas.auth import CreateUserInput
from app.services import auth_service, reminder_service, sync_service, telegram_service
from app.services.auth_service import UserAlreadyExistsError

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


def send_reminders(settings: Settings) -> int:
    engine = create_db_engine(settings.database_url)
    try:
        with create_session_factory(engine)() as session:
            counts = reminder_service.generate_reminders(session)
    finally:
        engine.dispose()
    print(
        f"Reminders added: {counts.follow_up_due} follow-up, {counts.interview_upcoming} interview."
    )
    return 0


def telegram_command(command: str, settings: Settings) -> int:
    link = build_telegram(settings)
    if link is None:
        print("Telegram is not configured.", file=sys.stderr)
        return 1
    engine = create_db_engine(settings.database_url)
    try:
        with create_session_factory(engine)() as session:
            if command == "telegram-deliver":
                delivery = telegram_service.deliver_reminders(session, link)
                print(f"Digest sent: {delivery.sent} ({delivery.notifications} reminders).")
            else:
                result = telegram_service.poll(session, link)
                print(f"Messages: {result.received} received, {result.accepted} accepted.")
    except AppError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    return 0


def github_sync(settings: Settings) -> int:
    link = build_github(settings)
    if link is None:
        print("GitHub sync is not configured.", file=sys.stderr)
        return 1
    engine = create_db_engine(settings.database_url)
    try:
        with create_session_factory(engine)() as session:
            pushed = sync_service.push(session, link)
            pulled = sync_service.pull(session, link)
    except AppError as exc:
        print(exc.message, file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(
        f"Pushed {pushed.pushed}, unchanged {pushed.unchanged}, conflicts {pushed.conflicts}, "
        f"failed {pushed.failed}; decisions applied {pulled.applied}, failed {pulled.failed}."
    )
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
    commands.add_parser("send-reminders", help="Add due follow-up and interview reminders")
    commands.add_parser("telegram-deliver", help="Send the reminder digest to Telegram")
    commands.add_parser("telegram-poll", help="Handle new Telegram commands")
    commands.add_parser("github-sync", help="Push sanitized records, pull decisions")
    args = parser.parse_args(argv)

    settings = settings or get_settings()
    if args.command == "send-reminders":
        return send_reminders(settings)
    if args.command.startswith("telegram-"):
        return telegram_command(args.command, settings)
    if args.command == "github-sync":
        return github_sync(settings)
    return create_user(args.username, settings, read_password)


if __name__ == "__main__":
    sys.exit(main())
