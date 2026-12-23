"""The user's own projects, typed or approved from a resume proposal."""

from sqlalchemy import JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPk


class Project(TimestampMixin, Base):
    __tablename__ = "projects"

    id: Mapped[UUIDPk]
    name: Mapped[str] = mapped_column(String(200))
    # Case- and space-insensitive name: importing the same resume twice cannot duplicate.
    name_key: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    role: Mapped[str | None] = mapped_column(String(200))
    period: Mapped[str | None] = mapped_column(String(100))  # as written, e.g. "2023 - now"
    tech_stack: Mapped[list[str]] = mapped_column(JSON, default=list)
    url: Mapped[str | None] = mapped_column(String(2000))
