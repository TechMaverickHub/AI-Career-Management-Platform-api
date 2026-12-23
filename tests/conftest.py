"""Shared fixtures: a migrated temporary database, settings isolated from .env, an app,
the local user and auth headers.

The default run uses SQLite files. With TEST_POSTGRES_URL set to a Postgres server (an admin
connection, e.g. `postgresql+psycopg://postgres:postgres@127.0.0.1:55432/postgres`), every
test that uses `database_url` gets its own Postgres database instead (task 022).
"""

import os
import shutil
import uuid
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
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import Settings, normalize_database_url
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
POSTGRES_ADMIN_URL = normalize_database_url(os.environ.get("TEST_POSTGRES_URL", ""))
POSTGRES_TEMPLATE = "career_test_template"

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
        "openrouter_api_key": None,
        "github_sync_token": None,
        "job_trigger_token": None,
        "cors_allowed_origins": [ALLOWED_ORIGIN],
        **overrides,
    }
    return Settings(_env_file=None, **values)


@pytest.fixture(scope="session", autouse=True)
def cheap_password_hash() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(security, "_password_hash", CHEAP_PASSWORD_HASH)
        yield


def postgres_url(database: str) -> str:
    url = make_url(POSTGRES_ADMIN_URL).set(database=database)
    return url.render_as_string(hide_password=False)


def postgres_admin(*statements: str) -> None:
    """CREATE / DROP DATABASE cannot run inside a transaction."""
    engine = create_engine(POSTGRES_ADMIN_URL, isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as connection:
            for statement in statements:
                connection.execute(text(statement))
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def migrated_template(tmp_path_factory: pytest.TempPathFactory) -> str:
    """One database migrated to head, the same way the real database is built.

    SQLite: Alembic disposes its engine when done, which checkpoints the WAL into the file, so
    the file alone is a complete copy. Postgres: a template database for CREATE DATABASE.
    """
    if POSTGRES_ADMIN_URL:
        postgres_admin(
            f"DROP DATABASE IF EXISTS {POSTGRES_TEMPLATE} WITH (FORCE)",
            f"CREATE DATABASE {POSTGRES_TEMPLATE}",
        )
        url = postgres_url(POSTGRES_TEMPLATE)
    else:
        url = sqlite_url(tmp_path_factory.mktemp("template") / "template.db")
    command.upgrade(alembic_config(url), "head")
    return url


@pytest.fixture
def database_url(tmp_path: Path, migrated_template: str) -> Iterator[str]:
    """A fresh copy of the migrated template, so every test still has its own database."""
    if not POSTGRES_ADMIN_URL:
        path = tmp_path / "test.db"
        shutil.copyfile(make_url(migrated_template).database or "", path)
        yield sqlite_url(path)
        return
    name = f"career_test_{uuid.uuid4().hex[:12]}"
    postgres_admin(f"CREATE DATABASE {name} TEMPLATE {POSTGRES_TEMPLATE}")
    yield postgres_url(name)
    postgres_admin(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture
def settings(database_url: str) -> Settings:
    return make_settings(database_url=database_url)


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    app = create_app(settings)
    # Fakes by default: no test may reach a real LLM provider (a local Ollama included).
    app.state.llm_providers = {name: FakeProvider(name) for name in PROVIDER_NAMES}
    app.state.llm_providers["openrouter"].configured = False  # no key, like a fresh install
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
