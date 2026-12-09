"""Recruiters and the history of interactions with them.

Private data: names, contact details, notes and messages stay in this database. They are
never sent to an LLM provider or GitHub, and never written to logs or audit events.
"""

from datetime import date, datetime
from typing import Literal, get_args

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check, utc_now
from app.models.company import Company

InteractionType = Literal["email", "call", "message", "meeting", "other"]
INTERACTION_TYPES: tuple[str, ...] = get_args(InteractionType)


class Recruiter(TimestampMixin, Base):
    __tablename__ = "recruiters"

    id: Mapped[UUIDPk]
    name: Mapped[str] = mapped_column(String(200))
    company_id: Mapped[str | None] = mapped_column(ForeignKey("companies.id"), index=True)
    email: Mapped[str | None] = mapped_column(String(254))
    phone: Mapped[str | None] = mapped_column(String(30))
    notes: Mapped[str | None] = mapped_column(Text)
    # Latest interaction_date; stored so the list can sort by it without a subquery.
    last_contacted_at: Mapped[datetime | None] = mapped_column(index=True)

    company: Mapped[Company | None] = relationship(lazy="joined")
    interactions: Mapped[list["RecruiterInteraction"]] = relationship(
        back_populates="recruiter", cascade="all, delete-orphan", passive_deletes=True
    )


class RecruiterInteraction(Base):
    """Something that already happened: a call, an email, a message, a meeting."""

    __tablename__ = "recruiter_interactions"
    __table_args__ = (enum_check("interaction_type", INTERACTION_TYPES),)

    id: Mapped[UUIDPk]
    recruiter_id: Mapped[str] = mapped_column(
        ForeignKey("recruiters.id", ondelete="CASCADE"), index=True
    )
    interaction_type: Mapped[str] = mapped_column(String(20))
    message: Mapped[str | None] = mapped_column(Text)
    interaction_date: Mapped[datetime] = mapped_column(default=utc_now)
    next_follow_up: Mapped[date | None]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)

    recruiter: Mapped[Recruiter] = relationship(back_populates="interactions")
