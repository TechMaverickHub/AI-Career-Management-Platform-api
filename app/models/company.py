"""Companies that post jobs."""

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check

CREDIBILITY_STATUSES = ("unknown", "verified", "suspicious")
WATCHLIST_STATUSES = ("none", "watching", "excluded")


class Company(TimestampMixin, Base):
    __tablename__ = "companies"
    __table_args__ = (
        enum_check("credibility_status", CREDIBILITY_STATUSES),
        enum_check("watchlist_status", WATCHLIST_STATUSES),
    )

    id: Mapped[UUIDPk]
    name: Mapped[str] = mapped_column(String(200))
    # Case-folded, whitespace-collapsed name: "Acme  Corp" and "acme corp" are one company.
    name_key: Mapped[str] = mapped_column(String(200), unique=True)
    website: Mapped[str | None] = mapped_column(String(500))
    industry: Mapped[str | None] = mapped_column(String(100))
    credibility_status: Mapped[str] = mapped_column(
        String(20), default="unknown", server_default="unknown"
    )
    watchlist_status: Mapped[str] = mapped_column(String(20), default="none", server_default="none")
    notes: Mapped[str | None] = mapped_column(Text)
