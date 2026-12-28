"""Settings: the editable LLM provider choices, read-only config, and live provider status.

Keys and secrets are never returned; they stay in .env.
"""

from fastapi import APIRouter

from app.core.config import Settings
from app.core.database import DbSession
from app.core.dependencies import AppSettings, CurrentUser, LLMProviders
from app.integrations.llm.registry import DEFAULT_MODELS
from app.models.app_settings import AppSettings as AppSettingsRow
from app.models.app_settings import ProviderName
from app.models.base import utc_now
from app.schemas.common import Envelope, error_responses, success_response
from app.schemas.settings import (
    EnvironmentSettings,
    LLMSettings,
    ProviderModelsResponse,
    ProviderStatusResponse,
    SettingsResponse,
    SettingsUpdate,
)
from app.services import settings_service

router = APIRouter(prefix="/settings", tags=["settings"])


def _response(row: AppSettingsRow, config: Settings) -> SettingsResponse:
    groq_key, openrouter_key = config.groq_api_key, config.openrouter_api_key
    return SettingsResponse(
        llm=LLMSettings(
            primary_provider=row.llm_primary_provider,
            fallback_enabled=row.llm_fallback_enabled,
            models={**DEFAULT_MODELS, **row.llm_models},
            call_log_enabled=row.llm_call_log_enabled,
        ),
        environment=EnvironmentSettings(
            log_level=config.log_level,
            jwt_expires_minutes=config.jwt_expires_minutes,
            cors_allowed_origins=config.cors_allowed_origins,
            llm_timeout_seconds=config.llm_timeout_seconds,
            groq_api_key_set=bool(groq_key and groq_key.get_secret_value()),
            openrouter_api_key_set=bool(openrouter_key and openrouter_key.get_secret_value()),
        ),
        updated_at=row.updated_at,
    )


@router.get(
    "",
    summary="Settings (non-secret)",
    description="Editable LLM provider choices plus read-only configuration from `.env`.",
    responses=error_responses(401),
)
def get_settings(_: CurrentUser, db: DbSession, config: AppSettings) -> Envelope[SettingsResponse]:
    return success_response(_response(settings_service.get_or_create(db), config))


@router.patch(
    "",
    summary="Update the LLM provider choices",
    description=(
        "Partial: `primary_provider` (`groq|ollama|openrouter`), `fallback_enabled`, "
        "`models.{groq,ollama,openrouter}` (OpenRouter ids must end `:free`), `call_log_enabled` "
        "(keeps prompt and reply text). Free only; there is never a paid fallback. Keys stay in "
        "`.env`."
    ),
    responses=error_responses(401, 422),
)
def update_settings(
    body: SettingsUpdate, _: CurrentUser, db: DbSession, config: AppSettings
) -> Envelope[SettingsResponse]:
    row = settings_service.update(db, body)
    return success_response(_response(row, config), message="Settings updated.")


@router.get(
    "/providers",
    summary="LLM provider status (live)",
    description=(
        "Calls each provider's model list: `status` (`ok|unreachable|unauthorized|"
        "not_configured|error`), whether the chosen model is offered, and latency. "
        "Never returns keys."
    ),
    responses=error_responses(401),
)
def get_provider_status(
    _: CurrentUser, db: DbSession, providers: LLMProviders
) -> Envelope[list[ProviderStatusResponse]]:
    checked_at = utc_now()
    statuses = [
        ProviderStatusResponse(
            name=status.name,
            role=status.role,
            model=status.model,
            configured=status.configured,
            status=status.health.status,
            model_available=status.health.model_available,
            latency_ms=status.health.latency_ms,
            checked_at=checked_at,
        )
        for status in settings_service.provider_statuses(db, providers)
    ]
    return success_response(statuses)


@router.get(
    "/providers/{name}/models",
    summary="Models a provider offers (live)",
    description=(
        "For OpenRouter only free, JSON-capable ids. A listed model can still be refused when "
        "no host serves it without collecting data. 503 if the list cannot be read."
    ),
    responses=error_responses(401, 422, 503),
)
def list_provider_models(
    name: ProviderName, _: CurrentUser, providers: LLMProviders
) -> Envelope[ProviderModelsResponse]:
    models = settings_service.provider_models(providers, name)
    return success_response(ProviderModelsResponse(provider=name, models=models))
