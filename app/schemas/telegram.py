"""Telegram contracts (task 017)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class TelegramStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    configured: bool
    last_polled_at: datetime | None
    last_delivered_at: datetime | None


class DeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    sent: bool
    notifications: int


class PollResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    received: int
    accepted: int
    ignored: int
