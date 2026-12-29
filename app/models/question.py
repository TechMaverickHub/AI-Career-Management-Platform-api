"""The question bank: the user's own questions and answers, revised on a spacing schedule.

The text is the user's: never written to audit events, and sent to an LLM (sanitized) only when
the user practises the question (task 031).
"""

from datetime import date, datetime
from typing import Literal

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPk, utc_now
from app.models.skill import Skill

ReviewResult = Literal["knew", "forgot"]
# Days until a card is due again, by the box "knew" moves it to (box 1 first).
INTERVAL_DAYS = (1, 3, 7, 14, 30)


def today() -> date:
    return utc_now().date()


class Question(TimestampMixin, Base):
    __tablename__ = "questions"
    __table_args__ = (CheckConstraint(f"box BETWEEN 0 AND {len(INTERVAL_DAYS)}", name="box_range"),)

    id: Mapped[UUIDPk]
    question: Mapped[str] = mapped_column(String(1000))
    answer: Mapped[str | None] = mapped_column(Text)
    # SET NULL: the question outlives the skill, interview or project it came from.
    skill_id: Mapped[str | None] = mapped_column(
        ForeignKey("skills.id", ondelete="SET NULL"), index=True
    )
    interview_id: Mapped[str | None] = mapped_column(
        ForeignKey("interviews.id", ondelete="SET NULL"), index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), index=True
    )
    box: Mapped[int] = mapped_column(default=0, server_default="0")
    # A date, not a time: a card reviewed late one evening is still due the next morning.
    due_on: Mapped[date] = mapped_column(default=today, index=True)
    review_count: Mapped[int] = mapped_column(default=0, server_default="0")
    forgot_count: Mapped[int] = mapped_column(default=0, server_default="0")
    last_reviewed_at: Mapped[datetime | None]

    skill: Mapped[Skill | None] = relationship(lazy="joined")
