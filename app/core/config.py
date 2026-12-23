"""Application settings, read from the environment and an optional `.env` file."""

from functools import lru_cache

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SECRET_LENGTH = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    log_level: str = "INFO"
    # Relative to the working directory: run the app and Alembic from the repo root. Hosted
    # (task 022): a Neon Postgres URL; `postgres://` and `postgresql://` are accepted.
    database_url: str = "sqlite:///./data/career.db"
    # The React dev server; JSON list in the environment, e.g. '["http://localhost:5173"]'.
    cors_allowed_origins: list[str] = ["http://localhost:5173"]

    # Required, no default: a guessable signing key would let anyone forge a token.
    jwt_secret_key: SecretStr
    jwt_expires_minutes: int = 60
    # Swagger UI and /openapi.json; the public instance turns them off (task 022).
    docs_enabled: bool = True
    # Lets GitHub Actions start scheduled jobs over HTTP (task 022). Unset: the route is off.
    job_trigger_token: SecretStr | None = None

    # LLM providers (task 013), free tier only. Without a key Groq is "not configured".
    groq_api_key: SecretStr | None = None
    groq_base_url: str = "https://api.groq.com/openai/v1"
    ollama_base_url: str = "http://127.0.0.1:11434/v1"
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    llm_timeout_seconds: float = 60.0

    # Telegram (task 017): all three, or Telegram is not configured. Commands are accepted
    # only from this user in this chat.
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: int | None = None
    telegram_user_id: int | None = None

    # GitHub sync (task 018): a private repo, `owner/name`. Locally the token is read from
    # Windows Credential Manager under this generic-credential target; a hosted instance has
    # none and sets GITHUB_SYNC_TOKEN as a secret environment variable instead (task 022).
    github_sync_repo: str | None = None
    github_sync_branch: str = "main"
    github_token_credential: str = "ai-career-platform/github"
    github_sync_token: SecretStr | None = None

    # Backups (task 020): verified copies of the SQLite file; the newest `backup_keep` stay.
    backup_dir: str = "./data/backups"
    backup_keep: int = Field(8, ge=1, le=100)

    @field_validator("jwt_secret_key", "job_trigger_token")
    @classmethod
    def secret_is_long_enough(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_SECRET_LENGTH:
            raise ValueError(f"must be at least {MIN_SECRET_LENGTH} characters")
        return value

    @field_validator("database_url")
    @classmethod
    def use_the_installed_postgres_driver(cls, value: str) -> str:
        return normalize_database_url(value)


def normalize_database_url(url: str) -> str:
    """Neon gives `postgresql://...`; SQLAlchemy reads that as psycopg2, which is not
    installed. Point it at psycopg (3)."""
    for scheme in ("postgres://", "postgresql://"):
        if url.startswith(scheme):
            return "postgresql+psycopg://" + url.removeprefix(scheme)
    return url


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  (required fields come from the environment)
