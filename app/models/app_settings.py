"""User-editable settings: one row, created on first read. Secrets never live here (.env)."""

from typing import Literal, get_args

from sqlalchemy import JSON, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check

# Matches app.integrations.llm.registry.PROVIDER_NAMES; the CHECK keeps the database honest.
ProviderName = Literal["groq", "ollama", "openrouter"]
PROVIDER_NAMES: tuple[str, ...] = get_args(ProviderName)


class AppSettings(TimestampMixin, Base):
    __tablename__ = "app_settings"
    __table_args__ = (enum_check("llm_primary_provider", PROVIDER_NAMES),)

    id: Mapped[UUIDPk]
    llm_primary_provider: Mapped[str] = mapped_column(String(20))
    # The other provider is used when the primary fails, unless this is off.
    llm_fallback_enabled: Mapped[bool]
    llm_models: Mapped[dict[str, str]] = mapped_column(JSON)
    # Keeps prompt and reply text for debugging (llm_call_logs).
    llm_call_log_enabled: Mapped[bool] = mapped_column(default=False, server_default=false())
