"""Shared fixtures: a migrated temporary database, settings isolated from .env, an app,
the local user and auth headers."""

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import Settings
from app.integrations.jobs.registry import SOURCE_NAMES
from app.integrations.llm.registry import PROVIDER_NAMES
from app.main import create_app
from app.models.auth import User
from app.services import auth_service
from tests.fakes import FakeJobSource, FakeProvider

ALLOWED_ORIGIN = "http://localhost:5173"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_SECRET = "test-signing-key-" * 3
TEST_USERNAME = "owner"
TEST_PASSWORD = "correct horse battery"

# Still argon2id, at the lowest cost argon2 accepts: production's cost is a property of
# app/core/security.py, not of what the tests check, and it was most of the suite's time.
PRODUCTION_PASSWORD_HASH = security._password_hash
CHEAP_PASSWORD_HASH = PasswordHash((Argon2Hasher(time_cost=1, memory_cost=8, parallelism=1),))


def alembic_config(database_url: str) -> Config:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.attributes["database_url"] = database_url
    return config


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path.as_posix()}"


def make_settings(**overrides: Any) -> Settings:
    """Settings that ignore the developer's .env, and any provider key in the environment."""
    values: dict[str, Any] = {
        "jwt_secret_key": TEST_SECRET,
        "groq_api_key": None,
        "cors_allowed_origins": [ALLOWED_ORIGIN],
        **overrides,
    }
    return Settings(_env_file=None, **values)


@pytest.fixture(scope="session", autouse=True)
def cheap_password_hash() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(security, "_password_hash", CHEAP_PASSWORD_HASH)
        yield


@pytest.fixture(scope="session")
def migrated_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One SQLite file migrated to head, the same way the real database is built.

    Alembic disposes its engine when done, which checkpoints the WAL into the file, so the
    file alone is a complete copy.
    """
    path = tmp_path_factory.mktemp("template") / "template.db"
    command.upgrade(alembic_config(sqlite_url(path)), "head")
    return path


@pytest.fixture
def database_url(tmp_path: Path, migrated_template: Path) -> str:
    """A fresh copy of the migrated template, so every test still has its own database."""
    path = tmp_path / "test.db"
    shutil.copyfile(migrated_template, path)
    return sqlite_url(path)


@pytest.fixture
def settings(database_url: str) -> Settings:
    return make_settings(database_url=database_url)


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    app = create_app(settings)
    # Fakes by default: no test may reach a real LLM provider (a local Ollama included).
    app.state.llm_providers = {name: FakeProvider(name) for name in PROVIDER_NAMES}
    app.state.job_sources = {name: FakeJobSource(name) for name in SOURCE_NAMES}
    app.state.telegram = None  # tests that need it install a FakeTelegram link
    app.state.github = None  # likewise FakeGitHub
    return app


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
