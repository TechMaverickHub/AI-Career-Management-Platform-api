"""Skills and the evidence behind them.

A verified skill is backed by evidence the user supplied. Later features may rely on it, so
its material facts (name, proficiency) cannot change without an approval.
"""

from datetime import datetime
from typing import Literal, get_args

from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPk, enum_check, utc_now

Proficiency = Literal["beginner", "intermediate", "advanced", "expert"]
VerificationStatus = Literal["unverified", "verified"]
EvidenceSourceType = Literal[
    "certificate", "project", "work_experience", "assessment", "publication", "other"
]
PROFICIENCIES: tuple[str, ...] = get_args(Proficiency)
VERIFICATION_STATUSES: tuple[str, ...] = get_args(VerificationStatus)
EVIDENCE_SOURCE_TYPES: tuple[str, ...] = get_args(EvidenceSourceType)


class Skill(TimestampMixin, Base):
    __tablename__ = "skills"
    __table_args__ = (
        enum_check("proficiency", PROFICIENCIES),
        enum_check("verification_status", VERIFICATION_STATUSES),
    )

    id: Mapped[UUIDPk]
    name: Mapped[str] = mapped_column(String(100))
    # normalise_text(name): "Python" and " python " are one skill.
    name_key: Mapped[str] = mapped_column(String(100), unique=True)
    category: Mapped[str | None] = mapped_column(String(50))
    proficiency: Mapped[str | None] = mapped_column(String(20))
    verification_status: Mapped[str] = mapped_column(
        String(20), default="unverified", server_default="unverified"
    )
    last_assessed_at: Mapped[datetime | None]

    evidence: Mapped[list["SkillEvidence"]] = relationship(
        back_populates="skill",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="SkillEvidence.verified_at",
    )


class SkillEvidence(Base):
    __tablename__ = "skill_evidence"
    __table_args__ = (enum_check("source_type", EVIDENCE_SOURCE_TYPES),)

    id: Mapped[UUIDPk]
    skill_id: Mapped[str] = mapped_column(ForeignKey("skills.id", ondelete="CASCADE"), index=True)
    source_type: Mapped[str] = mapped_column(String(20))
    source_reference: Mapped[str | None] = mapped_column(String(500))
    evidence_description: Mapped[str] = mapped_column(Text)
    verified_at: Mapped[datetime] = mapped_column(default=utc_now)

    skill: Mapped[Skill] = relationship(back_populates="evidence")
