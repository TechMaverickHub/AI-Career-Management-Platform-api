"""Profile recommendations, the user's decisions on them, and the Naukri update queue.

Nothing here talks to Naukri. An approved Naukri-section change becomes a queue item; the
browser helper (task 019) fills it in and the user saves it themselves.
"""

from datetime import datetime
from typing import Any, Literal, get_args

from sqlalchemy import JSON, CheckConstraint, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check, utc_now

Section = Literal["key_skills", "headline", "verified_skill", "career_memory"]
SECTIONS: tuple[str, ...] = get_args(Section)
# Sections whose approval becomes a Naukri update; verified_skill changes apply locally.
NAUKRI_SECTIONS = ("key_skills", "headline")
RecommendationStatus = Literal["pending", "approved", "rejected", "superseded", "expired"]
RECOMMENDATION_STATUSES: tuple[str, ...] = get_args(RecommendationStatus)
Decision = Literal["approved", "rejected", "edited"]
DECISIONS: tuple[str, ...] = get_args(Decision)
DECIDED_BY = ("api", "telegram", "github")
# The Naukri update workflow (architecture.md), in lower case. 012 uses approved and queued.
UPDATE_STATUSES = (
    "draft",
    "validated",
    "pending_approval",
    "approved",
    "queued",
    "local_revalidation",
    "ready_for_review",
    "user_saved",
    "verified",
    "rejected",
    "expired",
    "stale",
    "failed",
    "manual_action_required",
)


class ProfileRecommendation(TimestampMixin, Base):
    __tablename__ = "profile_recommendations"
    __table_args__ = (
        enum_check("section", SECTIONS),
        enum_check("status", RECOMMENDATION_STATUSES),
        CheckConstraint("confidence BETWEEN 0 AND 100", name="confidence_range"),
    )

    id: Mapped[UUIDPk]
    section: Mapped[str] = mapped_column(String(30), index=True)
    original_content: Mapped[str | None] = mapped_column(Text)
    suggested_content: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(String(500))
    supporting_evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    confidence: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="pending", server_default="pending")
    # The rule set ("rules-1.0") now; the prompt version once an LLM writes suggestions.
    prompt_version: Mapped[str] = mapped_column(String(50))
    # What the recommendation changes when it is not a Naukri section (the skill, for now).
    entity_type: Mapped[str | None] = mapped_column(String(50))
    entity_id: Mapped[str | None] = mapped_column(String(36), index=True)
    proposed_changes: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    expires_at: Mapped[datetime]

    decisions: Mapped[list["ProfileApproval"]] = relationship(
        back_populates="recommendation",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="ProfileApproval.decided_at",
        lazy="selectin",
    )
    update: Mapped["ProfileUpdateQueueItem | None"] = relationship(
        back_populates="recommendation", lazy="selectin"
    )


class ProfileApproval(Base):
    """One decision on a recommendation. Rows are only added: the history is the record."""

    __tablename__ = "profile_approvals"
    __table_args__ = (enum_check("decision", DECISIONS), enum_check("decided_by", DECIDED_BY))

    id: Mapped[UUIDPk]
    recommendation_id: Mapped[str] = mapped_column(
        ForeignKey("profile_recommendations.id", ondelete="CASCADE"), index=True
    )
    decision: Mapped[str] = mapped_column(String(20))
    edited_content: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(default=utc_now)
    decided_by: Mapped[str] = mapped_column(String(20), default="api", server_default="api")

    recommendation: Mapped[ProfileRecommendation] = relationship(back_populates="decisions")


class ProfileUpdateQueueItem(Base):
    __tablename__ = "profile_update_queue"
    __table_args__ = (
        enum_check("status", UPDATE_STATUSES),
        enum_check("section", NAUKRI_SECTIONS),
    )

    id: Mapped[UUIDPk]
    recommendation_id: Mapped[str] = mapped_column(
        ForeignKey("profile_recommendations.id"), unique=True
    )
    # profile_update:{recommendation_id}: a retried approval can't queue a second update.
    idempotency_key: Mapped[str] = mapped_column(String(100), unique=True)
    section: Mapped[str] = mapped_column(String(30))
    approved_content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), index=True)
    queued_at: Mapped[datetime | None] = mapped_column(index=True)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    processed_at: Mapped[datetime | None]
    failure_reason: Mapped[str | None] = mapped_column(String(500))

    recommendation: Mapped[ProfileRecommendation] = relationship(back_populates="update")
    verifications: Mapped[list["ProfileUpdateVerification"]] = relationship(
        back_populates="update",
        cascade="all, delete-orphan",
        order_by="ProfileUpdateVerification.created_at",
    )


class ProfileUpdateVerification(Base):
    """What the helper saw after the user saved (019). Metadata only: the screenshot stays on
    the user's machine; its hash and file name identify it."""

    __tablename__ = "profile_update_verifications"

    id: Mapped[UUIDPk]
    update_id: Mapped[str] = mapped_column(
        ForeignKey("profile_update_queue.id", ondelete="CASCADE"), index=True
    )
    screenshot_sha256: Mapped[str] = mapped_column(String(64))
    screenshot_ref: Mapped[str | None] = mapped_column(String(500))
    content_matched: Mapped[bool]
    captured_at: Mapped[datetime]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)

    update: Mapped[ProfileUpdateQueueItem] = relationship(back_populates="verifications")
