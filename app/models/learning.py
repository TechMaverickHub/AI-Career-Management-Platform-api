"""Learning activities: courses, books, projects and practice, optionally tied to a skill."""

from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check
from app.models.skill import Skill

LearningStatus = Literal["planned", "in_progress", "completed", "dropped"]
LEARNING_STATUSES: tuple[str, ...] = get_args(LearningStatus)


class LearningActivity(TimestampMixin, Base):
    __tablename__ = "learning_activities"
    __table_args__ = (
        enum_check("status", LEARNING_STATUSES),
        CheckConstraint("hours_spent >= 0", name="hours_not_negative"),
        # completed_at belongs to a completed activity and only to one.
        CheckConstraint(
            "(status = 'completed') = (completed_at IS NOT NULL)", name="completed_at_matches"
        ),
    )

    id: Mapped[UUIDPk]
    # SET NULL: the record of learning outlives the skill it was for.
    skill_id: Mapped[str | None] = mapped_column(
        ForeignKey("skills.id", ondelete="SET NULL"), index=True
    )
    activity: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="planned", server_default="planned")
    hours_spent: Mapped[float] = mapped_column(default=0.0, server_default="0")
    evidence: Mapped[str | None] = mapped_column(Text)
    completed_at: Mapped[datetime | None]

    skill: Mapped[Skill | None] = relationship(lazy="joined")
