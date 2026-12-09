"""Shared fixtures: a migrated temporary database, settings isolated from .env, an app,
the local user and auth headers."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.main import create_app
from app.models.auth import User
from app.services import auth_service

ALLOWED_ORIGIN = "http://localhost:5173"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_SECRET = "test-signing-key-" * 3
TEST_USERNAME = "owner"
TEST_PASSWORD = "correct horse battery"


def alembic_config(database_url: str) -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    return config


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def make_settings(**overrides: Any) -> Settings:
    """Settings that ignore the developer's .env."""
    values: dict[str, Any] = {
        "jwt_secret_key": TEST_SECRET,
        "cors_allowed_origins": [ALLOWED_ORIGIN],
        **overrides,
    }
    return Settings(_env_file=None, **values)


@pytest.fixture
def database_url(tmp_path: Path) -> str:
    """A fresh SQLite file migrated to head, the same way the real database is built."""
    url = sqlite_url(tmp_path / "test.db")
    command.upgrade(alembic_config(url), "head")
    return url


@pytest.fixture
def settings(database_url: str) -> Settings:
    return make_settings(database_url=database_url)


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    # Unhandled errors must come back as the 500 envelope, not be re-raised into the test.
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def db_session(app: FastAPI) -> Iterator[Session]:
    with app.state.session_factory() as session:
        yield session


@pytest.fixture
def user(db_session: Session) -> User:
    return auth_service.create_user(db_session, TEST_USERNAME, TEST_PASSWORD)


def login(client: TestClient, username: str = TEST_USERNAME, password: str = TEST_PASSWORD):
    return client.post("/api/v1/auth/login", json={"username": username, "password": password})


@pytest.fixture
def auth_headers(client: TestClient, user: User) -> dict[str, str]:
    token = login(client).json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}
