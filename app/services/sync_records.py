"""The sanitized documents pushed to GitHub (task 018).

Sanitized by choosing fields (no salary, contact details, recruiters, applications, notes,
memory, evidence or conversations) and by passing every string through `sanitize_text`.
Serialised deterministically, so unchanged data gives identical bytes and is not pushed again.
"""

import json
from collections.abc import Callable
from typing import Any

from sqlalchemy.orm import Session

from app.repositories import (
    career_profile_repository,
    profile_optimizer_repository,
    skills_repository,
)
from app.services.career_profile_service import build_snapshot_content
from app.utils.sanitization import sanitize_text

PROFILE_PATH = "sync/profile.json"
SKILLS_PATH = "sync/skills.json"
QUEUE_PATH = "sync/update_queue.json"
DECISIONS_PATH = "sync/inbox/decisions.json"
# Approved Naukri updates still waiting for the cloud "publish the queue" workflow.
WAITING_UPDATE_STATUSES = ("approved", "queued")


def profile(session: Session) -> dict[str, Any]:
    current = career_profile_repository.get_profile(session)
    return {"profile": build_snapshot_content(current) if current else None}


def skills(session: Session) -> dict[str, Any]:
    return {
        "skills": [
            {
                "name": skill.name,
                "category": skill.category,
                "proficiency": skill.proficiency,
                "verification_status": skill.verification_status,
            }
            for skill in skills_repository.all_skills(session)
        ]
    }


def update_queue(session: Session) -> dict[str, Any]:
    items = profile_optimizer_repository.updates_with_status(session, WAITING_UPDATE_STATUSES)
    return {
        "updates": [
            {
                "id": item.id,
                "section": item.section,
                "approved_content": item.approved_content,
                "status": item.status,
                "queued_at": item.queued_at.isoformat() if item.queued_at else None,
            }
            for item in items
        ]
    }


# Each pushed file and how it is built. A new record type is a new entry here.
DOCUMENTS: dict[str, Callable[[Session], dict[str, Any]]] = {
    PROFILE_PATH: profile,
    SKILLS_PATH: skills,
    QUEUE_PATH: update_queue,
}


def serialise(document: dict[str, Any]) -> bytes:
    text = json.dumps(_sanitized(document), indent=2, sort_keys=True, ensure_ascii=False)
    return (text + "\n").encode("utf-8")


def _sanitized(value: Any) -> Any:
    if isinstance(value, str):
        return sanitize_text(value)
    if isinstance(value, dict):
        return {key: _sanitized(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_sanitized(item) for item in value]
    return value
