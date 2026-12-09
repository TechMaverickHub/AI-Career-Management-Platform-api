"""The single career profile and its versioned, sanitized snapshots."""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, CheckConstraint, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPk, utc_now

SNAPSHOT_SOURCES = ("manual", "import")


class CareerProfile(TimestampMixin, Base):
    __tablename__ = "career_profiles"
    __table_args__ = (
        CheckConstraint(
            "experience_years IS NULL OR experience_years BETWEEN 0 AND 60",
            name="experience_years_range",
        ),
    )

    id: Mapped[UUIDPk]
    target_roles: Mapped[list[str]] = mapped_column(JSON, default=list)
    experience_years: Mapped[float | None]
    preferred_locations: Mapped[list[str]] = mapped_column(JSON, default=list)
    preferred_company_types: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Private: never copied into snapshots, AI input or sync records. Whole rupees per year.
    current_salary: Mapped[int | None]
    expected_salary: Mapped[int | None]
    career_goals: Mapped[str | None] = mapped_column(Text)


class ProfileSnapshot(Base):
    """An immutable, sanitized copy of the profile, written when that content changes."""

    __tablename__ = "profile_snapshots"
    __table_args__ = (
        CheckConstraint(
            "source IN ('" + "', '".join(SNAPSHOT_SOURCES) + "')", name="source_allowed"
        ),
    )

    id: Mapped[UUIDPk]
    profile_version: Mapped[int] = mapped_column(unique=True)
    sanitized_content: Mapped[dict[str, Any]] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(20))
    captured_at: Mapped[datetime] = mapped_column(default=utc_now)
