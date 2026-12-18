import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_settings_fail_fast_without_a_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)

    with pytest.raises(ValidationError, match="jwt_secret_key"):
        Settings(_env_file=None)


def test_settings_reject_a_short_jwt_secret() -> None:
    with pytest.raises(ValidationError, match="at least 32 characters"):
        Settings(_env_file=None, jwt_secret_key="too-short")


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        (
            "postgresql://u:p@host/db?sslmode=require",
            "postgresql+psycopg://u:p@host/db?sslmode=require",
        ),
        ("postgres://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        ("postgresql+psycopg://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        ("sqlite:///./data/career.db", "sqlite:///./data/career.db"),
    ],
)
def test_neon_urls_use_the_installed_driver(given: str, expected: str) -> None:
    settings = Settings(_env_file=None, jwt_secret_key="k" * 32, database_url=given)

    assert settings.database_url == expected


def test_a_short_job_trigger_token_is_rejected() -> None:
    with pytest.raises(ValidationError, match="at least 32 characters"):
        Settings(_env_file=None, jwt_secret_key="k" * 32, job_trigger_token="short")
