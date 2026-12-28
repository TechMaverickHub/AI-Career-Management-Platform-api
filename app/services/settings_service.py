"""Editable settings (the LLM provider choices) and provider status. Keys stay in .env."""

from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.exceptions import ProviderUnavailableError
from app.integrations.llm.base import LLMProvider, ProviderHealth
from app.integrations.llm.errors import ProviderError
from app.integrations.llm.registry import DEFAULT_MODELS, PROVIDER_NAMES
from app.models.app_settings import AppSettings
from app.repositories import settings_repository as repository
from app.schemas.settings import SettingsUpdate
from app.services import audit_service

DEFAULT_PRIMARY = "groq"


@dataclass(frozen=True)
class ProviderStatus:
    name: str
    role: str  # primary, fallback or disabled
    model: str
    configured: bool
    health: ProviderHealth


def get_or_create(session: Session) -> AppSettings:
    """The settings row, created with the defaults on first use."""
    row = repository.get(session)
    if row is not None:
        return row
    row = AppSettings(
        llm_primary_provider=DEFAULT_PRIMARY,
        llm_fallback_enabled=True,
        llm_models=dict(DEFAULT_MODELS),
    )
    repository.add(session, row)
    session.commit()
    return row


def update(session: Session, data: SettingsUpdate) -> AppSettings:
    row = get_or_create(session)
    changed: list[str] = []
    if data.primary_provider is not None and data.primary_provider != row.llm_primary_provider:
        row.llm_primary_provider = data.primary_provider
        changed.append("primary_provider")
    if data.fallback_enabled is not None and data.fallback_enabled != row.llm_fallback_enabled:
        row.llm_fallback_enabled = data.fallback_enabled
        changed.append("fallback_enabled")
    if data.call_log_enabled is not None and data.call_log_enabled != row.llm_call_log_enabled:
        row.llm_call_log_enabled = data.call_log_enabled
        changed.append("call_log_enabled")
    models = {**row.llm_models, **data.models.model_dump(exclude_none=True)} if data.models else {}
    if models and models != row.llm_models:
        row.llm_models = models  # a new dict, so the JSON column is seen as changed
        changed.append("models")
    if changed:
        # Field names only: model names are harmless, but the audit log stays metadata.
        audit_service.record_event(
            session, "settings.updated", "Settings updated.", metadata={"fields": changed}
        )
    session.commit()
    return row


def provider_order(row: AppSettings) -> list[str]:
    """The providers to try, primary first; the other one only if the fallback is on."""
    others = [name for name in PROVIDER_NAMES if name != row.llm_primary_provider]
    return [row.llm_primary_provider, *(others if row.llm_fallback_enabled else [])]


def model_for(row: AppSettings, provider: str) -> str:
    return row.llm_models.get(provider) or DEFAULT_MODELS[provider]


def provider_models(providers: Mapping[str, LLMProvider], name: str) -> list[str]:
    try:
        return sorted(providers[name].list_models())
    except ProviderError as exc:
        raise ProviderUnavailableError() from exc


def provider_statuses(
    session: Session, providers: Mapping[str, LLMProvider]
) -> list[ProviderStatus]:
    """Live status of every provider (calls each one's model list)."""
    row = get_or_create(session)
    order = provider_order(row)
    statuses = []
    for name in PROVIDER_NAMES:
        provider = providers[name]
        role = "primary" if name == order[0] else "fallback" if name in order else "disabled"
        model = model_for(row, name)
        health = provider.health_check(model)
        statuses.append(ProviderStatus(name, role, model, provider.configured, health))
    return statuses
