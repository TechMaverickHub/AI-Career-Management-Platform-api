"""In-app notifications. Created by the system (reminders now, more producers later),
listed and marked read by the user."""

from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPk, enum_check, utc_now

NotificationType = Literal["follow_up_due", "interview_upcoming", "naukri_action_required"]
NOTIFICATION_TYPES: tuple[str, ...] = get_args(NotificationType)
Priority = Literal["low", "normal", "high"]
PRIORITIES: tuple[str, ...] = get_args(Priority)
Channel = Literal["in_app", "telegram"]
CHANNELS: tuple[str, ...] = get_args(Channel)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        enum_check("notification_type", NOTIFICATION_TYPES),
        enum_check("priority", PRIORITIES),
        enum_check("channel", CHANNELS),
    )

    id: Mapped[UUIDPk]
    notification_type: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(String(1000))
    priority: Mapped[str] = mapped_column(String(10), default="normal", server_default="normal")
    channel: Mapped[str] = mapped_column(String(10), default="in_app", server_default="in_app")
    # What the notification is about, so a client can link to it.
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(36))
    # Unique: a rerun of a scheduled job finds the key and creates nothing. Null for one-offs.
    idempotency_key: Mapped[str | None] = mapped_column(String(200), unique=True)
    read_at: Mapped[datetime | None]
    # Put in a Telegram digest (017); each notification is sent once.
    telegram_sent_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
