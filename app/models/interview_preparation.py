"""Generated interview preparation. The newest row per interview is current; older rows are
history. `content` is the validated agent output (focus areas, questions, questions to ask).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPk, utc_now


class InterviewPreparation(Base):
    __tablename__ = "interview_preparations"

    id: Mapped[UUIDPk]
    interview_id: Mapped[str] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), index=True
    )
    content: Mapped[dict[str, Any]] = mapped_column(JSON)
    agent_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
