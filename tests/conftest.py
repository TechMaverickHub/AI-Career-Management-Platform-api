"""Shared fixtures: a migrated temporary database, settings isolated from .env, an app."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

ALLOWED_ORIGIN = "http://localhost:5173"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def alembic_config(database_url: str) -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    return config


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


@pytest.fixture
def database_url(tmp_path: Path) -> str:
    """A fresh SQLite file migrated to head, the same way the real database is built."""
    url = sqlite_url(tmp_path / "test.db")
    command.upgrade(alembic_config(url), "head")
    return url


@pytest.fixture
def settings(database_url: str) -> Settings:
    return Settings(
        _env_file=None, cors_allowed_origins=[ALLOWED_ORIGIN], database_url=database_url
    )


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    # Unhandled errors must come back as the 500 envelope, not be re-raised into the test.
    return TestClient(app, raise_server_exceptions=False)
