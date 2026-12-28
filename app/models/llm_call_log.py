"""The opt-in log of LLM calls, for debugging. It holds prompt and reply text, unlike the audit
log, so it is off by default, capped, and can be cleared."""

from datetime import datetime

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPk, utc_now


class LLMCallLog(Base):
    """One attempt at one provider."""

    __tablename__ = "llm_call_logs"

    id: Mapped[UUIDPk]
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(100))
    prompt_id: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(16))
    schema_name: Mapped[str] = mapped_column(String(100))
    attempt: Mapped[int]
    outcome: Mapped[str] = mapped_column(String(32))
    latency_ms: Mapped[int]
    http_status: Mapped[int | None]
    system_text: Mapped[str] = mapped_column(Text)
    user_text: Mapped[str] = mapped_column(Text)
    response_body: Mapped[str | None] = mapped_column(Text)
    error_detail: Mapped[str | None] = mapped_column(Text)
