"""Interviews, each belonging to an application.

Feedback and the strength, weakness and next-action lists are the user's notes (they may
name interviewers). They stay local and are never written to audit events.
"""

from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.application import Application
from app.models.base import Base, TimestampMixin, UUIDPk, enum_check

InterviewType = Literal[
    "phone_screen",
    "technical",
    "system_design",
    "behavioral",
    "hr",
    "managerial",
    "take_home",
    "other",
]
INTERVIEW_TYPES: tuple[str, ...] = get_args(InterviewType)
MAX_ROUND = 20


class Interview(TimestampMixin, Base):
    __tablename__ = "interviews"
    __table_args__ = (
        enum_check("interview_type", INTERVIEW_TYPES),
        CheckConstraint(f"round BETWEEN 1 AND {MAX_ROUND}", name="round_range"),
        # Two "round 2"s for one application is almost always a typo.
        UniqueConstraint("application_id", "round"),
    )

    id: Mapped[UUIDPk]
    # CASCADE: an application with interviews must stay deletable (no interview delete).
    application_id: Mapped[str] = mapped_column(
        ForeignKey("applications.id", ondelete="CASCADE"), index=True
    )
    round: Mapped[int]
    interview_type: Mapped[str] = mapped_column(String(20))
    scheduled_at: Mapped[datetime | None] = mapped_column(index=True)
    feedback: Mapped[str | None] = mapped_column(Text)
    strengths: Mapped[list[str]] = mapped_column(JSON, default=list)
    weaknesses: Mapped[list[str]] = mapped_column(JSON, default=list)
    next_actions: Mapped[list[str]] = mapped_column(JSON, default=list)

    application: Mapped[Application] = relationship(lazy="joined")
