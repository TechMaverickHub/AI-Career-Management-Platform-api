"""One practice answer to a bank question, with the AI feedback and the user's own rating."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPk, utc_now


class QuestionAttempt(Base):
    __tablename__ = "question_attempts"
    __table_args__ = (CheckConstraint("rating BETWEEN 1 AND 5", name="rating_range"),)

    id: Mapped[UUIDPk]
    question_id: Mapped[str] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), index=True
    )
    # Set when this answers the parent's follow-up "why" instead of the question itself.
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("question_attempts.id", ondelete="CASCADE"), index=True
    )
    answer: Mapped[str] = mapped_column(Text)
    # None until a provider replies; a failed call still keeps the answer.
    feedback: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    rating: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
