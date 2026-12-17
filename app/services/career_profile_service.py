"""Career profile rules: one profile, full replacement, sanitized snapshots on change."""

from collections.abc import Sequence
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.models.career_profile import CareerProfile, ProfileSnapshot
from app.repositories import career_profile_repository as repository
from app.schemas.career_profile import CareerProfileInput
from app.services import audit_service
from app.utils.sanitization import sanitize_text

SnapshotSource = Literal["manual", "import"]

# The fields that make the profile useful for matching. current_salary is optional by choice.
COMPLETENESS_FIELDS = (
    "target_roles",
    "experience_years",
    "preferred_locations",
    "preferred_company_types",
    "expected_salary",
    "career_goals",
)


def find_profile(session: Session) -> CareerProfile | None:
    """The profile if it exists. Unlike get_or_create_profile, never writes."""
    return repository.get_profile(session)


def missing_fields(profile: CareerProfile | None) -> list[str]:
    """Completeness fields that are empty (null, [] or blank text)."""
    if profile is None:
        return list(COMPLETENESS_FIELDS)
    return [field for field in COMPLETENESS_FIELDS if getattr(profile, field) in (None, [], "")]


def latest_snapshot_version(session: Session) -> int | None:
    latest = repository.get_latest_snapshot(session)
    return latest.profile_version if latest else None


def get_or_create_profile(session: Session) -> CareerProfile:
    """The single profile; created empty on first use so clients never see "no profile"."""
    profile = repository.get_profile(session)
    if profile is not None:
        return profile
    profile = CareerProfile()
    repository.add(session, profile)
    session.commit()
    return profile


def build_snapshot_content(profile: CareerProfile) -> dict[str, Any]:
    """What a snapshot may hold. Salaries are left out: snapshots may leave the machine."""
    return {
        "target_roles": list(profile.target_roles),
        "experience_years": profile.experience_years,
        "preferred_locations": list(profile.preferred_locations),
        "preferred_company_types": list(profile.preferred_company_types),
        "career_goals": sanitize_text(profile.career_goals) if profile.career_goals else None,
    }


def replace_profile(
    session: Session, data: CareerProfileInput, source: SnapshotSource
) -> tuple[CareerProfile, ProfileSnapshot | None]:
    """Replace every field; write a snapshot only if its sanitized content changed."""
    profile = get_or_create_profile(session)
    for field, value in data.model_dump().items():
        setattr(profile, field, value)

    snapshot = _snapshot_if_changed(session, profile, source)
    _record_saved(session, profile, snapshot, source)
    session.commit()
    return profile, snapshot


def _record_saved(
    session: Session,
    profile: CareerProfile,
    snapshot: ProfileSnapshot | None,
    source: SnapshotSource,
) -> None:
    version = snapshot.profile_version if snapshot else None
    action = "imported" if source == "import" else "updated"
    suffix = f" (snapshot v{version})" if version else " (no new snapshot)"
    audit_service.record_event(
        session,
        f"career_profile.{action}",
        f"Career profile {action}{suffix}.",
        entity_type="career_profile",
        entity_id=profile.id,
        metadata={"snapshot_version": version, "source": source},
    )


def _snapshot_if_changed(
    session: Session, profile: CareerProfile, source: SnapshotSource
) -> ProfileSnapshot | None:
    content = build_snapshot_content(profile)
    latest = repository.get_latest_snapshot(session)
    if latest is not None and latest.sanitized_content == content:
        return None
    version = latest.profile_version + 1 if latest else 1
    snapshot = ProfileSnapshot(profile_version=version, sanitized_content=content, source=source)
    repository.add(session, snapshot)
    return snapshot


def list_snapshots(
    session: Session, offset: int, limit: int
) -> tuple[Sequence[ProfileSnapshot], int]:
    return repository.list_snapshots(session, offset, limit), repository.count_snapshots(session)
