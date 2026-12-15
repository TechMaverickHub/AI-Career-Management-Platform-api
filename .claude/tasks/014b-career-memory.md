# 014b — Career memory and the approval pause

Status: ✅ Done. Phase P3. Branch `task/014b-career-memory` off `task/014-langgraph-core`.

## Goal

Durable facts about the user (goals, preferences, constraints, facts) that the assistant
proposes from chat and the user approves. Approved memories become context for later
answers. A chat that proposes a memory **pauses** (run `awaiting_approval`) and **resumes**
when the user decides; the resume is recorded as a linked run. Material memory changes need
approval (architecture.md "Human approval": material career-memory changes).

## Decisions taken with the user (2026-12-15)

- **Memories are proposed by the assistant.** The chat workflow extracts durable facts from the
  user's message with the LLM, and each waits for approval. There is no create endpoint
  (matches the spec: `GET` and `PATCH` only).
- **Material = content or kind.** A PATCH changing either creates an approval draft (409
  `APPROVAL_REQUIRED` with `recommendation_id`, as for verified skills). Archiving and
  restoring apply directly.
- **Pauses are approval rows** (from 014a): no checkpointer.

## Scope

In:
- **Model:** `career_memories`, plus `agent_runs.resumed_from_run_id`. The
  `profile_recommendations.section` CHECK gains `career_memory`. Migration `0016`.
- **Workflow:** `answer → extract_memory → request_approval → END`. Extraction runs only when
  the message contains a first-person statement; `request_approval` runs only when proposals
  exist.
- **Prompt:** `prompts/memory_extraction/v1.md`, with output model `MemoryProposals`.
- **`memory_service`:**
  - proposals and drafts;
  - applying decisions;
  - resuming the paused run;
  - listing;
  - PATCH;
  - active memories as context.
- **Routes:** `GET /assistant/memory`, `PATCH /assistant/memory/{id}`. Decisions go through the
  existing `POST /profile-optimizer/recommendations/{id}/approve|reject`.
- **Decision handlers per section:** the optimizer's approve/reject dispatch through a handler
  table (`verified_skill`, `career_memory`, Naukri sections), replacing the `if`.
- **Chat:** the response gains `pending_approvals`, and the context gains a `memory` section.

Out:
- Editing a proposed memory's text before approval: reject it and restate, or PATCH it after
  approval.
- Telegram approvals (017).
- Memory search and embeddings.

## Architecture decisions

- **`career_memories`:**
  - `id`, `kind` CHECK `goal|preference|constraint|fact`, `content` (≤ 300)
  - `status` CHECK `pending|active|rejected|archived|expired`
  - `version` (starts at 1, +1 per approved change)
  - `source_run_id` FK `agent_runs` SET NULL, `source_message_id` FK `conversation_messages`
    SET NULL
  - timestamps
- **Extraction:**
  - **Gate:** a deterministic first-person cue (`I`, `I'm`, `my`, `me`, `we`) avoids a second
    LLM call on plain questions. It matters: Groq's free plan allows about 100 requests a day.
  - **Output:** `MemoryProposals {memories: [{kind, content, quote}]}`, at most 3.
  - **Evidence attribution:** `quote` must appear in the (sanitized) message, which is an
    unsupported-claim check.
  - **Rejected:** content holding a sanitization mask (`[email]`, `[phone]`, `[url]`); contact
    details are never stored as memory.
  - **Skipped:** duplicates of active or pending memories (same normalised kind and content).
  - **Failure:** extraction failures (provider or validation) are a partial result. The answer
    is still returned, the failure is audited on the run, and the run completes.
- **Pause:**
  - Each proposal creates a `pending` memory and a pending recommendation (section
    `career_memory`, `entity_type` `career_memory`, `proposed_changes {action: "create"}`).
  - The run ends `awaiting_approval` with `pending_approvals` = recommendation ids.
- **Resume:**
  - Approving or rejecting a `career_memory` recommendation applies it:
    - **create:** `active` / `rejected`;
    - **update:** the new kind or content, `version + 1` / unchanged.
  - If the memory came from a paused run, a linked run is recorded (`workflow_name
    "memory_decision"`, `resumed_from_run_id`) with `decision.applied`. When the paused run has
    no pending memory approvals left, it becomes `completed` (`approvals.resolved`).
  - The resume is plain service code: applying a decision is deterministic, so a graph would
    add nothing.
- **Expiry:** recommendations expire after 14 days (012). On listing, pending memories whose
  recommendation is `expired` or `superseded` become `expired`.
- **PATCH** `{kind?, content?, status?: active|archived}`:
  - Only `active` or `archived` memories (else 409).
  - A real kind or content change → draft (`proposed_changes {action: "update", kind?,
    content?}`; one pending per memory, newer supersedes), `memory.change_blocked` audited, 409
    `APPROVAL_REQUIRED`; nothing is applied, including a status change in the same request.
  - Status only → applied, audited `memory.updated`.
- **Context:** active memories become section `memory` (`[{kind, content}]`) for every intent.
  They are the user's own statements and pass the sanitization gate with the rest of the
  context.
- **Optimizer edit:** refused for `career_memory` as for `verified_skill` (structured
  changes).

## Edge cases and security

- No first-person cue → no extraction call. A quote not in the message → invalid → retried →
  fallback → partial result.
- Approving an update whose memory was archived meanwhile still applies; the memory stays
  archived.
- A failed answer: no extraction, the run fails (014a behaviour).
- The audit holds ids, kinds and counts, never memory text.

## Files

Create:
- `app/models/career_memory.py`
- `app/repositories/career_memory_repository.py`
- `app/services/memory_service.py`, `app/agents/memory_nodes.py`
- `prompts/memory_extraction/v1.md`, `migrations/versions/0016_career_memory.py`
- Tests: `tests/agents/test_memory_proposals.py`, `tests/api/test_career_memory.py`

Modify:
- `app/models/{agent,profile_optimizer,__init__}.py`
- `app/agents/{graph,intents,context,state}.py`
- `app/services/{assistant_service,profile_optimizer_service}.py`
- `app/schemas/{assistant,profile_optimizer}.py`, `app/api/v1/assistant.py`
- tests, docs

## Risks

| Risk | Mitigation |
|---|---|
| A second LLM call per chat uses free quota | Deterministic first-person gate; extraction failures never fail the chat |
| The model paraphrases and the quote check rejects good proposals | The prompt asks for an exact quote; rejected proposals cost only a retry and are audited |

## Checklist

- [x] Models, migration 0016, `alembic check`
- [x] Extraction nodes, prompt, pause and resume
- [x] memory_service, routes, optimizer handler table
- [x] Tests, ruff, pytest
- [x] Live check
- [x] Docs and handover

## Implementation decisions and deviations

- **Answer prompt v2:** `assistant_answer` moved to **v2**. The prompt now explains the
  `memory` context section and asks the model to respect constraints. v1 stays as it was,
  following the "never edit a version" rule.
- **Migration fix:** 0016 changes the `section` CHECK by hand (autogenerate can't see CHECK
  changes). The first attempt named the constraint without `op.f()`, so the naming convention
  doubled its prefix and the upgrade failed partway.
  - That left two **empty** leftovers in the dev database `data/career.db`: a `career_memories`
    table and `_alembic_tmp_agent_runs`.
  - I checked that both had 0 rows and that `agent_runs` was intact, then dropped them.
  - The fixed migration then upgraded, passed `alembic check`, and round-tripped.
- **Decision handler table:** the optimizer's approve/reject now dispatch through
  `_DECISION_HANDLERS`, replacing the `verified_skill` if/else. Reject also runs the handler,
  because memory proposals change state on rejection.
- **014a tests:** chats with first-person messages now trigger an extraction call, so those
  tests script an empty `{"memories": []}` reply.

## Summary

The assistant proposes career memories from first-person messages:
- Each proposed fact must quote the message and may not contain contact-detail masks; at most
  3 per message, and known facts are skipped.
- Each becomes a pending memory with an approval draft, and the run pauses
  (`awaiting_approval`).
- Approving or rejecting through the optimizer endpoints applies the decision, records a
  linked `memory_decision` run, and completes the paused run once nothing it proposed is
  pending.
- Approved memories become the `memory` context section.
- `PATCH /assistant/memory/{id}` archives or restores directly; kind or content changes create
  an approval draft (409 `APPROVAL_REQUIRED`).

## Architecture Notes

- **Gate:** a deterministic first-person check avoids a second LLM call on plain questions.
- **Partial result:** extraction failures (provider, quota, invalid output) never fail the
  chat. They are recorded on `node.extract_memory`.
- **Pause and resume use approval rows, not checkpoints.** Resuming is deterministic service
  code recorded as a linked run.
- `memory_service` never commits during decisions: the optimizer commits the decision and its
  effects as one transaction.

## Database Changes

Migration `0016_career_memory`:
- the `career_memories` table;
- `agent_runs.resumed_from_run_id`;
- `career_memory` added to the `profile_recommendations.section` CHECK.

It round-trips down and up and passes `alembic check`.

## API Changes

- **New:** `GET /assistant/memory`, `PATCH /assistant/memory/{id}`.
- **Changed:**
  - `POST /assistant/chat` gains `pending_approvals`.
  - `GET /assistant/runs/{id}` gains `resumed_from_run_id`.
  - The optimizer endpoints accept section `career_memory`; edit refuses it with 409.

## Frontend Changes

- The chat shows "remember this?" cards for `pending_approvals`, decided with the optimizer's
  approve and reject endpoints.
- A memory screen lists memories (filters by status and kind) and allows archive, restore, and
  edit. An edit returns 409 with a draft to approve.
- Run details show a linked `resumed_from_run_id`.

## Test Results

- `tests/agents/test_memory_proposals.py`: the first-person gate, quote verification, rejecting
  contact masks, kinds and length, extra fields, at most 3.
- `tests/api/test_career_memory.py`:
  - auth;
  - a stated fact pauses the run;
  - approve and reject resume it; approved memories become context, rejected ones never do;
  - each decision is a linked run;
  - no extraction without a first-person statement;
  - unquoted facts are rejected and the chat still answers;
  - quota during extraction keeps the answer;
  - known facts are not re-proposed;
  - archive applies but content changes need approval (version 2 after approval);
  - PATCH rules and refusing edits;
  - an expired proposal expires its memory;
  - list filters;
  - no memory text in the audit log.
- 014a tests updated for the extraction step and prompt v2.
- Full suite: **659 passed**. ruff check, ruff format, and `alembic check` are clean.
- **Live check** (uvicorn on 127.0.0.1, scratch database, `GROQ_API_KEY` cleared, Ollama off):
  - memory list empty, bad kind 422, unknown id 404;
  - a first-person chat → 503 with a failed run (the answer failed before extraction, as
    designed);
  - the optimizer list accepts `section=career_memory`.
- **Not verified:** no real LLM extraction was run.

## Future Work

- **Run confidence (015):** set `confidence` on runs once a deterministic basis exists.
- **Telegram approvals (017):** approve and reject memory drafts from Telegram.
- **Edit before approval:** edit a proposed memory's text before approving it, if wanted.
- **Opt-in smoke test:** a check against a real provider when one is configured.
