"""Job feed, collection run and market insight contracts."""

from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.job_feed import FeedProvider

Board = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_-]{1,100}$")]
CompanyName = Annotated[str, Field(min_length=1, max_length=200)]


class JobFeedCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    provider: FeedProvider
    board: Board  # the board token (Greenhouse) or site name (Lever) in the board's URL
    company_name: CompanyName


class JobFeedUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    company_name: CompanyName | None = None
    enabled: bool | None = None


class JobFeedResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    provider: str
    board: str
    company_name: str
    enabled: bool
    last_collected_at: datetime | None
    last_status: str  # never, ok, failed
    last_error: str | None  # not_found, unavailable, malformed
    created_at: datetime
    updated_at: datetime


class RefreshResponse(BaseModel):
    run_id: str


class CollectionRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str  # running, completed, partial, failed
    started_at: datetime
    completed_at: datetime | None
    feed_results: list[dict[str, Any]]
    expired: int
    archived: int


class CountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    jobs: int


class MarketInsightsResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    open_jobs: int
    new_last_7_days: int
    top_skills: list[CountResponse]
    top_locations: list[CountResponse]
    top_companies: list[CountResponse]
    by_source: list[CountResponse]
