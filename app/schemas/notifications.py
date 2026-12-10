"""Notification contracts. There is no create contract: notifications come from the system."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.models.notification import NotificationType, Priority
from app.schemas.common import PageParams


class NotificationSearchParams(PageParams):
    read: bool | None = None
    priority: Priority | None = None
    notification_type: NotificationType | None = None


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    notification_type: str
    title: str
    message: str
    priority: str
    channel: str
    entity_type: str | None
    entity_id: str | None
    read_at: datetime | None
    created_at: datetime


class ReadAllResponse(BaseModel):
    updated: int
