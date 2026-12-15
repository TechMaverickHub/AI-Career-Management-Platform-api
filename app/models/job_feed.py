"""Job feeds (company boards on a public job-board API) and the runs that collect them.

A feed's jobs carry the source name `{provider}:{board}`, so each feed's postings can be
expired on their own when the board stops listing them.
"""

from datetime import datetime
from typing import Any, Literal, get_args

from sqlalchemy import JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check, utc_now

FeedProvider = Literal["greenhouse", "lever"]
FEED_PROVIDERS: tuple[str, ...] = get_args(FeedProvider)
FeedStatus = Literal["never", "ok", "failed"]
FEED_STATUSES: tuple[str, ...] = get_args(FeedStatus)
RunStatus = Literal["running", "completed", "partial", "failed"]
RUN_STATUSES: tuple[str, ...] = get_args(RunStatus)


class JobFeed(TimestampMixin, Base):
    __tablename__ = "job_feeds"
    __table_args__ = (
        enum_check("provider", FEED_PROVIDERS),
        enum_check("last_status", FEED_STATUSES),
        UniqueConstraint("provider", "board"),
    )

    id: Mapped[UUIDPk]
    provider: Mapped[str] = mapped_column(String(20))
    board: Mapped[str] = mapped_column(String(100))
    company_name: Mapped[str] = mapped_column(String(200))  # the company its jobs belong to
    enabled: Mapped[bool] = mapped_column(default=True, server_default="1")
    last_collected_at: Mapped[datetime | None]
    last_status: Mapped[str] = mapped_column(String(20), default="never", server_default="never")
    last_error: Mapped[str | None] = mapped_column(String(20))  # a JobSourceError kind

    @property
    def source_name(self) -> str:
        return f"{self.provider}:{self.board}"


class JobCollectionRun(Base):
    __tablename__ = "job_collection_runs"
    __table_args__ = (enum_check("status", RUN_STATUSES),)

    id: Mapped[UUIDPk]
    status: Mapped[str] = mapped_column(String(20), default="running", server_default="running")
    started_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
    completed_at: Mapped[datetime | None]
    # [{feed_id, provider, board, status, error, fetched, created, seen, invalid}]
    feed_results: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    expired: Mapped[int] = mapped_column(default=0, server_default="0")
    archived: Mapped[int] = mapped_column(default=0, server_default="0")
