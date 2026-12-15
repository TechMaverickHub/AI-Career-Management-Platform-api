"""Telegram polling state: one row (task 017)."""

from datetime import datetime

from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPk


class TelegramState(Base):
    __tablename__ = "telegram_state"

    id: Mapped[UUIDPk]
    # The next getUpdates offset: every update below it was handled once.
    update_offset: Mapped[int] = mapped_column(default=0, server_default="0")
    last_polled_at: Mapped[datetime | None]
    last_delivered_at: Mapped[datetime | None]
