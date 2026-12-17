"""GitHub synchronisation (task 018): push sanitized records, pull cloud decisions.

Push: each document in `sync_records.DOCUMENTS` is written only if its content changed
(idempotency key `push:{path}:{sha256}`) and only over a file this app wrote last: if the
remote sha is not the one recorded in `sync_state.written_shas`, the push becomes a conflict
for the user to resolve. Pull: each decision in the inbox file is applied once
(`pull:{recommendation_id}:{decision}`) through the approval service, `decided_by=github`.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.orm import Session

from app.core.exceptions import AppError, ConflictError, IntegrationError, NotFoundError
from app.integrations.github.client import GitHubError, GitHubLink
from app.models.base import utc_now
from app.models.sync import SyncEvent, SyncState
from app.repositories import sync_repository as repository
from app.services import audit_service, profile_optimizer_service, sync_records

PushOutcome = Literal["pushed", "unchanged", "conflicts", "failed"]
Resolution = Literal["keep_local", "keep_remote"]
COMMIT_MESSAGE = "Sync {path} from the career platform"


class _Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendation_id: str = Field(min_length=1, max_length=36)
    decision: Literal["approved", "rejected"]


class _DecisionsFile(BaseModel):
    decisions: list[_Decision] = Field(max_length=500)


@dataclass(frozen=True)
class PushResult:
    pushed: int
    unchanged: int
    conflicts: int
    failed: int


@dataclass(frozen=True)
class PullResult:
    applied: int
    skipped: int
    failed: int


@dataclass(frozen=True)
class SyncStatus:
    configured: bool
    repo: str | None
    branch: str | None
    last_push_at: datetime | None
    last_pull_at: datetime | None
    events: dict[str, int]


def status(session: Session, link: GitHubLink | None) -> SyncStatus:
    state = repository.state(session)
    return SyncStatus(
        configured=link is not None,
        repo=link.repo if link else None,
        branch=link.branch if link else None,
        last_push_at=state.last_push_at if state else None,
        last_pull_at=state.last_pull_at if state else None,
        events=repository.count_by_status(session),
    )


def queue(session: Session, offset: int, limit: int) -> tuple[Sequence[SyncEvent], int]:
    return repository.open_events(session, offset, limit), repository.count_open(session)


def push(session: Session, link: GitHubLink | None) -> PushResult:
    link = _configured(link)
    state = _state(session)
    outcomes: Counter[str] = Counter()
    errors: list[str] = []
    for path, build in sync_records.DOCUMENTS.items():
        content = sync_records.serialise(build(session))
        outcome = _push_file(session, link, state, path, content, errors)
        outcomes[outcome] += 1
        session.commit()
    state.last_push_at = utc_now()
    result = PushResult(**{key: outcomes[key] for key in PushResult.__dataclass_fields__})
    _audit(session, "sync.pushed", "Sanitized records pushed to GitHub.", vars(result))
    session.commit()
    if result.failed == len(sync_records.DOCUMENTS):  # nothing got through: say why
        raise IntegrationError("github", errors[0])
    return result


def _push_file(
    session: Session,
    link: GitHubLink,
    state: SyncState,
    path: str,
    content: bytes,
    errors: list[str],
) -> PushOutcome:
    key = f"push:{path}:{hashlib.sha256(content).hexdigest()}"
    event = repository.get_by_key(session, key)
    if event is not None and event.sync_status == "synced":
        return "unchanged"
    if repository.open_conflict(session, path) is not None:
        return "conflicts"  # waits for POST sync/resolve-conflict
    event = event or _new_event(session, "sync_file", path, "push", key)
    try:
        remote = link.gateway.get_file(path)
        if remote is not None and remote.content == content:
            _written(state, path, remote.sha)
            _finish(event, "synced")
            return "unchanged"
        if remote is not None and remote.sha != state.written_shas.get(path):
            _finish(event, "conflict", {"path": path, "remote_sha": remote.sha})
            return "conflicts"
        sha = remote.sha if remote else None
        new_sha = link.gateway.put_file(path, content, COMMIT_MESSAGE.format(path=path), sha)
    except GitHubError as exc:
        errors.append(exc.kind)
        _finish(event, "failed", {"error": exc.kind})
        return "failed"
    _written(state, path, new_sha)
    _finish(event, "synced")
    return "pushed"


def pull(session: Session, link: GitHubLink | None) -> PullResult:
    link = _configured(link)
    try:
        remote = link.gateway.get_file(sync_records.DECISIONS_PATH)
    except GitHubError as exc:
        raise IntegrationError("github", exc.kind) from exc
    decisions = _parse(remote.content) if remote is not None else []
    outcomes: Counter[str] = Counter()
    for decision in decisions:
        outcomes[_apply(session, decision)] += 1
    _state(session).last_pull_at = utc_now()
    result = PullResult(outcomes["applied"], outcomes["skipped"], outcomes["failed"])
    _audit(session, "sync.pulled", "Decisions pulled from GitHub.", vars(result))
    session.commit()
    return result


def _parse(content: bytes) -> list[_Decision]:
    try:
        return _DecisionsFile.model_validate(json.loads(content)).decisions
    except (ValueError, ValidationError) as exc:  # JSON or schema: nothing is applied
        raise IntegrationError("github", "malformed") from exc


def _apply(session: Session, decision: _Decision) -> str:
    """Applies one decision once. The event is committed first, so a failing decision
    (rolled back) still leaves its record."""
    key = f"pull:{decision.recommendation_id}:{decision.decision}"
    if repository.get_by_key(session, key) is not None:
        return "skipped"
    event = _new_event(session, "profile_recommendation", decision.recommendation_id, "pull", key)
    session.commit()
    decide = (
        profile_optimizer_service.approve
        if decision.decision == "approved"
        else profile_optimizer_service.reject
    )
    try:
        _finish(event, "synced")
        decide(session, decision.recommendation_id, decided_by="github")
    except AppError as exc:
        session.rollback()
        _finish(event, "failed", {"error": exc.code})
        session.commit()
        return "failed"
    return "applied"


def resolve_conflict(
    session: Session, link: GitHubLink | None, event_id: str, resolution: Resolution
) -> SyncEvent:
    event = repository.get_event(session, event_id)
    if event is None:
        raise NotFoundError("Sync event")
    if event.sync_status != "conflict":
        raise ConflictError(
            f"This sync event is {event.sync_status}; only conflicts can be resolved.",
            field="sync_status",
            detail=event.sync_status,
        )
    state, path = _state(session), event.entity_id
    if resolution == "keep_remote":
        # The remote file becomes the baseline: the next local change overwrites it.
        _written(state, path, (event.conflict_data or {})["remote_sha"])
    else:
        _overwrite(session, _configured(link), state, path)
    _finish(event, "synced", {**(event.conflict_data or {}), "resolution": resolution})
    _audit(
        session,
        "sync.conflict_resolved",
        "Sync conflict resolved.",
        {"path": path, "resolution": resolution},
    )
    session.commit()
    return event


def _overwrite(session: Session, link: GitHubLink, state: SyncState, path: str) -> None:
    content = sync_records.serialise(sync_records.DOCUMENTS[path](session))
    try:
        remote = link.gateway.get_file(path)
        message = COMMIT_MESSAGE.format(path=path)
        sha = link.gateway.put_file(path, content, message, remote.sha if remote else None)
    except GitHubError as exc:
        raise IntegrationError("github", exc.kind) from exc
    _written(state, path, sha)


def _new_event(
    session: Session, entity_type: str, entity_id: str, operation: str, key: str
) -> SyncEvent:
    event = SyncEvent(
        entity_type=entity_type, entity_id=entity_id, operation=operation, idempotency_key=key
    )
    repository.add(session, event)
    return event


def _finish(event: SyncEvent, sync_status: str, data: dict | None = None) -> None:
    event.sync_status, event.conflict_data = sync_status, data
    event.synchronized_at = utc_now() if sync_status == "synced" else None


def _written(state: SyncState, path: str, sha: str) -> None:
    # A new dict: SQLAlchemy does not see in-place changes to a JSON column.
    state.written_shas = {**state.written_shas, path: sha}


def _state(session: Session) -> SyncState:
    state = repository.state(session)
    if state is None:
        state = SyncState(written_shas={})
        repository.add(session, state)
    return state


def _audit(session: Session, event_type: str, summary: str, metadata: dict) -> None:
    audit_service.record_event(session, event_type, summary, metadata=metadata)


def _configured(link: GitHubLink | None) -> GitHubLink:
    if link is None:
        raise ConflictError(
            "GitHub sync is not configured: set GITHUB_SYNC_REPO in .env and store the token "
            "in Windows Credential Manager."
        )
    return link
