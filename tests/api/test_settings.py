from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integrations.llm.base import ProviderHealth
from app.models.audit import AuditEvent
from tests.fakes import FakeProvider

SETTINGS = "/api/v1/settings"
PROVIDERS = f"{SETTINGS}/providers"
HEALTH = "/api/v1/dashboard/health"


@pytest.fixture
def fake_providers(app: FastAPI) -> dict[str, FakeProvider]:
    fakes = {
        "groq": FakeProvider(
            "groq", configured=False, health=ProviderHealth("not_configured", None, None)
        ),
        "ollama": FakeProvider("ollama", health=ProviderHealth("ok", False, 7)),
    }
    app.state.llm_providers = fakes  # no test reaches a real provider
    return fakes


def _patch(client: TestClient, headers: dict[str, str], body: dict[str, Any]) -> Any:
    return client.patch(SETTINGS, headers=headers, json=body)


@pytest.mark.parametrize(
    ("method", "path"), [("get", SETTINGS), ("patch", SETTINGS), ("get", PROVIDERS)]
)
def test_settings_need_authentication(client: TestClient, method: str, path: str) -> None:
    assert client.request(method, path).status_code == 401


def test_defaults_and_no_secrets(client: TestClient, auth_headers: dict[str, str]) -> None:
    response = client.get(SETTINGS, headers=auth_headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["llm"] == {
        "primary_provider": "groq",
        "fallback_enabled": True,
        "models": {"groq": "openai/gpt-oss-20b", "ollama": "llama3.1:8b"},
    }
    assert data["environment"]["groq_api_key_set"] is False
    assert "jwt_secret_key" not in str(data) and "database_url" not in str(data)


def test_a_set_key_is_reported_but_never_returned(
    app: FastAPI, client: TestClient, auth_headers: dict[str, str]
) -> None:
    app.state.settings = app.state.settings.model_copy(
        update={"groq_api_key": SecretStr("gsk-very-secret-value")}
    )

    body = client.get(SETTINGS, headers=auth_headers).text

    assert '"groq_api_key_set":true' in body
    assert "gsk-very-secret-value" not in body


def test_patch_is_partial_and_audited(
    client: TestClient, auth_headers: dict[str, str], db_session: Session
) -> None:
    first = _patch(client, auth_headers, {"primary_provider": "ollama"})
    second = _patch(client, auth_headers, {"models": {"ollama": " qwen2.5:7b "}})
    same = _patch(client, auth_headers, {"fallback_enabled": True})

    assert first.status_code == 200, first.text
    llm = second.json()["data"]["llm"]
    assert llm["primary_provider"] == "ollama"
    assert llm["models"] == {"groq": "openai/gpt-oss-20b", "ollama": "qwen2.5:7b"}
    assert same.json()["data"]["llm"]["fallback_enabled"] is True
    events = db_session.scalars(
        select(AuditEvent).where(AuditEvent.event_type == "settings.updated")
    ).all()
    # Two real changes; re-sending the current value is not one.
    assert [e.event_metadata["fields"] for e in events] == [["primary_provider"], ["models"]]


@pytest.mark.parametrize(
    "body",
    [
        {"primary_provider": "openai"},
        {"models": {"gemini": "flash"}},
        {"models": {"groq": "  "}},
        {"groq_api_key": "x"},
        {"fallback_enabled": "sometimes"},
    ],
)
def test_patch_validates(
    client: TestClient, auth_headers: dict[str, str], body: dict[str, Any]
) -> None:
    assert _patch(client, auth_headers, body).status_code == 422


def test_provider_status_shows_roles_and_health(
    client: TestClient, auth_headers: dict[str, str], fake_providers: dict[str, FakeProvider]
) -> None:
    data = client.get(PROVIDERS, headers=auth_headers).json()["data"]

    groq, ollama = data
    assert (groq["name"], groq["role"], groq["configured"], groq["status"]) == (
        "groq",
        "primary",
        False,
        "not_configured",
    )
    assert (ollama["role"], ollama["status"], ollama["model_available"], ollama["latency_ms"]) == (
        "fallback",
        "ok",
        False,
        7,
    )
    assert ollama["model"] == "llama3.1:8b"


def test_a_disabled_fallback_is_shown(
    client: TestClient, auth_headers: dict[str, str], fake_providers: dict[str, FakeProvider]
) -> None:
    _patch(client, auth_headers, {"primary_provider": "ollama", "fallback_enabled": False})

    roles = {
        p["name"]: p["role"] for p in client.get(PROVIDERS, headers=auth_headers).json()["data"]
    }

    assert roles == {"groq": "disabled", "ollama": "primary"}


def test_dashboard_health_lists_provider_configuration(
    client: TestClient, auth_headers: dict[str, str], fake_providers: dict[str, FakeProvider]
) -> None:
    data = client.get(HEALTH, headers=auth_headers).json()["data"]

    assert data["providers"] == {"groq": "not_configured", "ollama": "configured"}
