"""Job applications the user records. Never submitted by the API."""

from datetime import date
from typing import Literal, get_args

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check
from app.models.company import Company
from app.models.job import Job

ApplicationStatus = Literal[
    "planned", "applied", "screening", "interview", "offer", "accepted", "rejected", "withdrawn"
]
APPLICATION_STATUSES: tuple[str, ...] = get_args(ApplicationStatus)

# The status lifecycle: where each status may move next. Enforced by application_service;
# responses list the targets so clients offer only valid moves.
_WITHDRAWN = "withdrawn"
STATUS_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "planned": ("applied", _WITHDRAWN),
    "applied": ("screening", "interview", "offer", "rejected", _WITHDRAWN),
    "screening": ("interview", "offer", "rejected", _WITHDRAWN),
    "interview": ("offer", "rejected", _WITHDRAWN),
    "offer": ("accepted", "rejected", _WITHDRAWN),
    "accepted": (),
    "rejected": (),
    _WITHDRAWN: (),
}
FINAL_STATUSES = tuple(status for status, targets in STATUS_TRANSITIONS.items() if not targets)
OPEN_STATUSES = tuple(status for status in APPLICATION_STATUSES if status not in FINAL_STATUSES)


class Application(TimestampMixin, Base):
    __tablename__ = "applications"
    __table_args__ = (
        enum_check("status", APPLICATION_STATUSES),
        Index("ix_applications_status_next_follow_up", "status", "next_follow_up"),
    )

    id: Mapped[UUIDPk]
    # Unique: one application per job. Null for a role that was never imported as a job.
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id"), unique=True)
    company_id: Mapped[str] = mapped_column(ForeignKey("companies.id"), index=True)
    role: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="planned", server_default="planned")
    application_date: Mapped[date | None]
    next_follow_up: Mapped[date | None]
    resume_version: Mapped[str | None] = mapped_column(String(100))
    notes: Mapped[str | None] = mapped_column(Text)

    company: Mapped[Company] = relationship(lazy="joined")
    job: Mapped[Job | None] = relationship()
