from collections.abc import Iterator

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cli import main
from app.core.config import Settings
from app.core.security import verify_password
from app.models.auth import User

PASSWORD = "correct horse battery"


def _answers(*values: str):
    replies: Iterator[str] = iter(values)
    return lambda _prompt: next(replies)


def test_create_user_stores_a_lower_case_username_and_a_hash(
    settings: Settings, db_session: Session, capsys: pytest.CaptureFixture[str]
) -> None:
    code = main(["create-user", "--username", "Owner"], settings, _answers(PASSWORD, PASSWORD))

    assert code == 0
    user = db_session.scalars(select(User)).one()
    assert user.username == "owner"
    assert verify_password(PASSWORD, user.password_hash)
    assert PASSWORD not in capsys.readouterr().out


def test_create_user_refuses_a_second_user(settings: Settings, user: User) -> None:
    code = main(["create-user", "--username", "other"], settings, _answers(PASSWORD, PASSWORD))

    assert code == 1


@pytest.mark.parametrize(
    ("username", "first", "second"),
    [
        ("owner", PASSWORD, PASSWORD + "x"),
        ("owner", "short", "short"),
        ("no spaces", PASSWORD, PASSWORD),
    ],
    ids=["mismatch", "short-password", "bad-username"],
)
def test_create_user_rejects_bad_input(
    settings: Settings, db_session: Session, username: str, first: str, second: str
) -> None:
    code = main(["create-user", "--username", username], settings, _answers(first, second))

    assert code == 1
    assert db_session.scalars(select(User)).first() is None


@pytest.mark.parametrize("command", ["telegram-deliver", "telegram-poll"])
def test_telegram_commands_need_configuration(
    settings: Settings, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    assert main([command], settings) == 1
    assert "not configured" in capsys.readouterr().err


def test_github_sync_needs_configuration(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["github-sync"], settings) == 1
    assert "not configured" in capsys.readouterr().err
