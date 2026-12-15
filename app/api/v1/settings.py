"""Settings: the editable LLM provider choices, read-only config, and live provider status.

Keys and secrets are never returned; they stay in .env.
"""

from fastapi import APIRouter

from app.core.config import Settings
from app.core.database import DbSession
from app.core.dependencies import AppSettings, CurrentUser, LLMProviders
from app.models.app_settings import AppSettings as AppSettingsRow
from app.models.base import utc_now
from app.schemas.common import Envelope, error_responses, success_response
from app.schemas.settings import (
    EnvironmentSettings,
    LLMSettings,
    ProviderStatusResponse,
    SettingsResponse,
    SettingsUpdate,
)
from app.services import settings_service

router = APIRouter(prefix="/settings", tags=["settings"])


def _response(row: AppSettingsRow, config: Settings) -> SettingsResponse:
    key = config.groq_api_key
    return SettingsResponse(
        llm=LLMSettings(
            primary_provider=row.llm_primary_provider,
            fallback_enabled=row.llm_fallback_enabled,
            models=row.llm_models,
        ),
        environment=EnvironmentSettings(
            log_level=config.log_level,
            jwt_expires_minutes=config.jwt_expires_minutes,
            cors_allowed_origins=config.cors_allowed_origins,
            llm_timeout_seconds=config.llm_timeout_seconds,
            groq_api_key_set=bool(key and key.get_secret_value()),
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
        "Partial: `primary_provider` (`groq|ollama`), `fallback_enabled`, `models.{groq,ollama}`. "
        "Both providers are free tier; there is never a paid fallback. Keys stay in `.env`."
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
