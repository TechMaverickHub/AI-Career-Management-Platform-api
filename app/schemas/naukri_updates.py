"""Naukri update queue contracts (task 019)."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.profile_optimizer import UPDATE_STATUSES
from app.schemas.common import PageParams
from app.schemas.jobs import UtcDatetime

UpdateStatus = Literal[UPDATE_STATUSES]  # type: ignore[valid-type]


class UpdateSearchParams(PageParams):
    status: UpdateStatus | None = None


class VerificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    screenshot_sha256: str
    screenshot_ref: str | None
    content_matched: bool
    captured_at: datetime
    created_at: datetime


class UpdateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    recommendation_id: str
    section: str
    approved_content: str
    status: str
    queued_at: datetime | None
    created_at: datetime
    processed_at: datetime | None
    failure_reason: str | None
    verifications: list[VerificationResponse]


class FailInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, Field(min_length=1, max_length=2000)]


class ChallengeInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["captcha", "otp", "login", "unexpected"]


class VerificationInput(BaseModel):
    """Metadata only: the screenshot itself stays on the user's machine."""

    model_config = ConfigDict(extra="forbid")

    screenshot_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    screenshot_ref: Annotated[str, Field(min_length=1, max_length=500)] | None = None
    content_matched: bool
    captured_at: UtcDatetime  # offset required; stored and returned in UTC
