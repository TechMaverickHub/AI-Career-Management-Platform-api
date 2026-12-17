"""Career memory: assistant proposals, the user's decisions, and material-change protection.

- A proposal is a pending memory plus a pending approval draft (section `career_memory`). The
  run that proposed it pauses (`awaiting_approval`).
- A decision (through the optimizer's approve/reject) applies the draft. If the memory came
  from a paused run, a linked run records the decision, and the paused run completes once
  nothing it proposed is still pending.
- Changing an active memory's kind or content needs an approval. Archiving and restoring do
  not.

Nothing here commits except update_memory, which owns its request. The audit holds ids,
kinds and field names, never memory text.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import ApprovalRequiredError, ConflictError, NotFoundError
from app.models.career_memory import CareerMemory
from app.models.profile_optimizer import ProfileRecommendation
from app.repositories import career_memory_repository as repository
from app.repositories.career_memory_repository import SECTION, MemoryFilters
from app.schemas.assistant import MemorySearchParams, MemoryUpdate
from app.services import agent_run_service, audit_service, profile_recommendation_service
from app.services.agent_run_service import AuditEntry
from app.services.profile_recommendation_service import Draft
from app.utils.deduplication import normalise_text

MATERIAL_FIELDS = ("kind", "content")
CHANGEABLE_STATUSES = ("active", "archived")
# LLM-extracted, with the quote checked against the message: likely but not certain.
PROPOSAL_CONFIDENCE = 80


@dataclass(frozen=True)
class Proposal:
    kind: str
    content: str
    quote: str


def propose_from_run(
    session: Session, run_id: str, message_id: str, proposals: Sequence[Proposal]
) -> list[str]:
    """Pending memories and their drafts; returns the draft ids. Known facts are skipped."""
    known = {
        _key(m.kind, m.content) for m in repository.with_status(session, ("active", "pending"))
    }
    draft_ids: list[str] = []
    for proposal in proposals:
        if _key(proposal.kind, proposal.content) in known:
            continue
        known.add(_key(proposal.kind, proposal.content))
        memory = CareerMemory(
            kind=proposal.kind,
            content=proposal.content,
            source_run_id=run_id,
            source_message_id=message_id,
        )
        repository.add(session, memory)
        draft = _propose(session, memory, {"action": "create"}, _creation_draft(memory, proposal))
        draft_ids.append(draft.id)
    return draft_ids


def apply_decision(session: Session, recommendation: ProfileRecommendation, decision: str) -> None:
    """Called by the optimizer's approve/reject for section career_memory."""
    memory = get_memory(session, recommendation.entity_id or "")
    changes = recommendation.proposed_changes or {}
    if changes.get("action") == "create":
        memory.status = "active" if decision == "approved" else "rejected"
    elif decision == "approved":
        _apply_update(session, memory, changes)
    _resume_source_run(session, memory, recommendation, decision)


def update_memory(session: Session, memory_id: str, data: MemoryUpdate) -> CareerMemory:
    memory = get_memory(session, memory_id)
    if memory.status not in CHANGEABLE_STATUSES:
        raise ConflictError(
            f"This memory is {memory.status}; only active or archived memories can change.",
            field="status",
            detail=memory.status,
        )
    changes = {
        field: value
        for field, value in data.model_dump(exclude_unset=True).items()
        if value is not None and getattr(memory, field) != value
    }
    _refuse_material_change(session, memory, changes)
    if "status" in changes:
        memory.status = changes["status"]
        _record(session, memory, "updated", "Memory updated.", {"fields": ["status"]})
    session.commit()
    return memory


def search_memories(
    session: Session, params: MemorySearchParams
) -> tuple[Sequence[CareerMemory], int, dict[str, str]]:
    """Memories with their pending draft ids. Proposals that can no longer be decided expire."""
    profile_recommendation_service.expire_stale(session)
    repository.expire_unapproved(session)
    session.commit()
    filters = MemoryFilters(status=params.status, kind=params.kind)
    memories = repository.search(session, filters, params.offset, params.page_size)
    pending = repository.pending_recommendation_ids(session, [m.id for m in memories])
    return memories, repository.count(session, filters), pending


def active_for_context(session: Session) -> list[dict[str, str]]:
    return [
        {"kind": memory.kind, "content": memory.content}
        for memory in repository.with_status(session, ("active",))
    ]


def get_memory(session: Session, memory_id: str) -> CareerMemory:
    memory = repository.get(session, memory_id)
    if memory is None:
        raise NotFoundError("Memory")
    return memory


def _refuse_material_change(
    session: Session, memory: CareerMemory, changes: dict[str, Any]
) -> None:
    material = {field: changes[field] for field in MATERIAL_FIELDS if field in changes}
    if not material:
        return
    fields = sorted(material)
    _record(session, memory, "change_blocked", "Memory change needs approval.", {"fields": fields})
    draft = _propose(
        session, memory, {"action": "update", **material}, _update_draft(memory, material)
    )
    session.commit()
    raise ApprovalRequiredError(
        "Changing a memory's kind or content needs approval. An approval draft was created.",
        field=f"body.{fields[0]}",
        detail=f"memory: {', '.join(fields)} cannot change without an approval",
        recommendation_id=draft.id,
    )


def _propose(
    session: Session, memory: CareerMemory, changes: dict[str, Any], draft: Draft
) -> ProfileRecommendation:
    proposal = profile_recommendation_service.propose(
        session, replace(draft, proposed_changes=changes)
    )
    if proposal.recommendation is None:  # the same change is already waiting
        return profile_recommendation_service.pending_for(session, SECTION, memory.id)
    profile_recommendation_service.record(session, proposal.recommendation, "created")
    return proposal.recommendation


def _creation_draft(memory: CareerMemory, proposal: Proposal) -> Draft:
    return Draft(
        section=SECTION,
        content=_describe(memory.kind, memory.content),
        reason="The assistant noticed this in your message; it is remembered once you approve.",
        confidence=PROPOSAL_CONFIDENCE,
        evidence=[{"quote": proposal.quote, "message_id": memory.source_message_id}],
        entity_type=SECTION,
        entity_id=memory.id,
    )


def _update_draft(memory: CareerMemory, material: dict[str, Any]) -> Draft:
    new = {"kind": memory.kind, "content": memory.content, **material}
    return Draft(
        section=SECTION,
        content=_describe(new["kind"], new["content"]),
        original_content=_describe(memory.kind, memory.content),
        reason="You asked to change a memory; it changes once you approve.",
        confidence=100,
        evidence=[{"memory_id": memory.id, "fields": sorted(material)}],
        entity_type=SECTION,
        entity_id=memory.id,
    )


def _apply_update(session: Session, memory: CareerMemory, changes: dict[str, Any]) -> None:
    applied = {field: changes[field] for field in MATERIAL_FIELDS if field in changes}
    for field, value in applied.items():
        setattr(memory, field, value)
    memory.version += 1
    _record(
        session,
        memory,
        "change_approved",
        "Approved memory change applied.",
        {"fields": sorted(applied)},
    )


def _resume_source_run(
    session: Session, memory: CareerMemory, recommendation: ProfileRecommendation, decision: str
) -> None:
    """Record the decision as a run linked to the paused one; close the paused run when
    nothing it proposed is still pending."""
    if memory.source_run_id is None:
        return
    paused = agent_run_service.get_run(session, memory.source_run_id)
    if paused.status != "awaiting_approval":
        return
    resume = agent_run_service.start_run(
        session, paused.agent_name, "memory_decision", paused.conversation_id, paused.id
    )
    entry = AuditEntry(
        "decision.applied",
        input_reference=f"profile_recommendations:{recommendation.id}",
        output_reference=f"career_memories:{memory.id}",
        metadata={"decision": decision, "kind": memory.kind},
    )
    agent_run_service.log(session, resume.id, entry)
    agent_run_service.complete_run(session, resume, f"career_memories:{memory.id}")
    session.flush()  # the pending count below must see this memory's new status
    if repository.pending_for_run(session, paused.id) == 0:
        agent_run_service.resolve_paused_run(session, paused)


def _describe(kind: str, content: str) -> str:
    return f"{kind}: {content}"


def _key(kind: str, content: str) -> str:
    return f"{kind}:{normalise_text(content)}"


def _record(
    session: Session, memory: CareerMemory, action: str, summary: str, metadata: dict[str, Any]
) -> None:
    audit_service.record_event(
        session,
        f"memory.{action}",
        summary,
        entity_type="career_memory",
        entity_id=memory.id,
        metadata={"kind": memory.kind, **metadata},
    )
