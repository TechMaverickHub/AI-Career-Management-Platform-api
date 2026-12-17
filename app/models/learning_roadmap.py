"""Generated learning roadmaps. The newest row is the current roadmap; older ones are history.

`gaps` is the deterministic basis (missing skills of open jobs, with how many ask for each);
`items` is what the LLM proposed from it. Items are a snapshot: adopting one only records the
learning activity it became.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UUIDPk, utc_now


class LearningRoadmap(Base):
    __tablename__ = "learning_roadmaps"

    id: Mapped[UUIDPk]
    # [{skill, activity, reason, estimated_hours, adopted_activity_id}]
    items: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    gaps: Mapped[list[dict[str, Any]]] = mapped_column(JSON)  # [{skill, jobs}]
    agent_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(default=utc_now, index=True)
