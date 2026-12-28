"""Settings contracts. Secrets never appear: only whether a key is set."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.integrations.llm.base import HealthStatus
from app.integrations.llm.registry import FREE_SUFFIX
from app.models.app_settings import ProviderName

ModelName = Annotated[str, Field(min_length=1, max_length=100)]
# OpenRouter also sells models; there is never a paid call.
FreeModelName = Annotated[str, Field(max_length=100, pattern=f".+{FREE_SUFFIX}$")]


class ProviderModels(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    groq: ModelName | None = None
    ollama: ModelName | None = None
    openrouter: FreeModelName | None = None


class SettingsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary_provider: ProviderName | None = None
    fallback_enabled: bool | None = None
    models: ProviderModels | None = None
    call_log_enabled: bool | None = None


class LLMSettings(BaseModel):
    primary_provider: str
    fallback_enabled: bool
    models: dict[str, str]
    call_log_enabled: bool


class EnvironmentSettings(BaseModel):
    """Read-only configuration from .env; change it there and restart."""

    log_level: str
    jwt_expires_minutes: int
    cors_allowed_origins: list[str]
    llm_timeout_seconds: float
    groq_api_key_set: bool
    openrouter_api_key_set: bool


class SettingsResponse(BaseModel):
    llm: LLMSettings
    environment: EnvironmentSettings
    updated_at: datetime


class ProviderModelsResponse(BaseModel):
    provider: str
    models: list[str]


class ProviderStatusResponse(BaseModel):
    name: str
    role: str
    model: str
    configured: bool
    status: HealthStatus
    model_available: bool | None
    latency_ms: int | None
    checked_at: datetime
