"""Application settings, read from the environment and an optional `.env` file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    log_level: str = "INFO"
    # Relative to the working directory: run the app and Alembic from the repo root.
    database_url: str = "sqlite:///./data/career.db"
    # The React dev server; JSON list in the environment, e.g. '["http://localhost:5173"]'.
    cors_allowed_origins: list[str] = ["http://localhost:5173"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
