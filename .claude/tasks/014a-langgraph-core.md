# 014a — LangGraph core: typed state, the assistant workflow, runs and their audit

Status: ✅ Done. Phase P3. Branch `task/014-langgraph-core` off `dev`.

## Goal

A LangGraph workflow that answers a career question from sanitized, structured context, with:
- a typed state;
- one audit row per step;
- a run record naming provider, model and prompt version;
- persisted conversations.

This is P3's "one validated LangGraph workflow with audit records" (plan.md). Approval pauses
arrive in 014b with the first sensitive action that needs them (material memory changes).

## Decisions taken with the user (2026-12-15)

- **Split:**
  - **014a (this task):** the core, `agent_runs`/`agent_audit_logs`, conversations,
    `POST assistant/chat`, `GET assistant/conversations[/{id}]`, `GET assistant/runs/{id}`.
  - **014b:** career memory (`GET/PATCH assistant/memory`) and the approval pause.
- **Approval pauses = approval rows:** no checkpoint package. A workflow that reaches a
  sensitive action ends at an approval node, writes a pending approval row and marks the run
  `awaiting_approval`. The decision resumes it as a new run linked to the first. 014a adds the
  `awaiting_approval` run status; 014b uses it.

## Research (official sources, 2026-12-15)

- **langgraph 1.3.3** (requires Python ≥ 3.11). `StateGraph` accepts a TypedDict state (the
  docs prefer it for performance).
- `interrupt()` needs a checkpointer and a thread id. The durable SQLite checkpointer is a
  separate package with extra dependencies, so it is not used (decision above).
- langgraph pulls in `langsmith`, which traces to LangSmith's cloud when `LANGSMITH_TRACING`
  is set. The runner turns tracing off explicitly (`tracing_context(enabled=False)`), so no
  run data can leave the machine that way.

## Scope

In:
- **Dependency:** `langgraph` in `pyproject.toml`.
- **`app/agents/`:**
  - `state.py`: `AssistantState`, the documented fields plus `question`.
  - `intents.py`: deterministic intent classification.
  - `context.py`: sanitized context from services.
  - `nodes.py`, `graph.py`, `runner.py`.
- **Prompt:** `prompts/assistant_answer/v1.md`, with the output model `AssistantAnswer`.
- **Models:** `conversations`, `conversation_messages`, `agent_runs`, `agent_audit_logs`;
  migration `0015`.
- **Services:** `agent_run_service` (runs and their audit), `assistant_service` (chat,
  conversations).
- **Routes:** `POST assistant/chat`, `GET assistant/conversations`,
  `GET assistant/conversations/{id}`, `GET assistant/runs/{id}`.
- **`llm_service.generate_structured`:** gains an optional `validation_context` passed to
  Pydantic, so a validator can check a reply against the context it was given.

Out:
- Memory and approval pauses (014b).
- Specialised agents (015).
- Streaming replies.

## Architecture decisions

- **Graph:** `START → classify_intent → gather_context → answer → END`. Nodes get the session,
  providers and run id through LangGraph's `config["configurable"]`. The compiled graph is
  built once, and its dependencies are passed per run.
- **Intent is deterministic** (keywords → `jobs|applications|skills|learning|interviews|general`):
  an LLM call to route a question adds cost and a failure point for no measurable gain
  (CLAUDE.md "agents only where an LLM adds measurable value"). Each intent selects the
  context sections it needs; `general` uses all of them.
- **Context** (only what may leave the machine):

  | Section | Built from | Contents |
  |---|---|---|
  | `profile` | `build_snapshot_content` | sanitized goals; no salaries |
  | `skills` | skills | name, verified, proficiency |
  | `jobs` | jobs | counts by status, top 5 recommendations (title, company, match score) |
  | `applications` | applications | counts by status, follow-ups due |
  | `learning` | learning | counts by status, hours |
  | `interviews` | interviews | total, upcoming |

  Never sent: recruiters, contact details, salaries, resumes, conversation history. Only the
  current question goes to the LLM, sanitized; earlier turns are stored locally and never
  sent (architecture.md lists conversation history as never part of a sanitized record).
- **Answer validation:** `AssistantAnswer {answer, sources}` (`extra="forbid"`, every field
  required, no schema keywords that strict mode rejects; limits are enforced by validators).
  - `sources` must be a subset of the sections actually sent; anything else is an unsupported
    claim, so the reply is invalid and handled by llm_service's retry and fallback.
  - The answer is 1–4000 characters after trimming.
- **Runs:**
  - `agent_runs`: `agent_name = "assistant"`, `workflow_name = "assistant_chat"`, provider,
    model, prompt version, `status` (`running|completed|failed|awaiting_approval`), `intent`,
    `confidence` (null: no deterministic basis yet), times, `error_summary` (fixed text).
  - `agent_audit_logs`: one row per node, plus `run.completed`/`run.failed`.
    - `sources` and validation results are recorded.
    - Input and output are references (`conversation_messages:{id}`), never text.
- **Failures:** the runner catches the provider errors (`PROVIDER_UNAVAILABLE`,
  `PROVIDER_QUOTA_EXCEEDED`), marks the run failed, and re-raises with a `run_id` detail.
  Unexpected exceptions are logged with `logger.exception`, the run is marked failed, and the
  exception is re-raised (coding-standards allows `except Exception` in the agent runner). The
  user's message and the failed run stay stored.
- **Transactions:** the conversation, user message and run are committed before the graph
  runs, because llm_service commits its own audit. The assistant message and run completion
  are committed after.

## Edge cases and security

- An unknown `conversation_id` → 404. An empty or over-long message → 422.
- A reply citing a section it wasn't given → invalid → retried → fallback → 503 if every
  provider fails; never stored.
- A question containing an email or phone number is masked before it leaves.
- Run details never include text, only references.

## Files

Create:
- `app/agents/{__init__,state,intents,context,nodes,graph,runner}.py`
- `app/models/agent.py`
- `app/repositories/{agent_runs_repository,conversations_repository}.py`
- `app/services/{agent_run_service,assistant_service}.py`
- `app/schemas/assistant.py`, `app/api/v1/assistant.py`
- `prompts/assistant_answer/v1.md`, `migrations/versions/0015_agents.py`
- Tests: `tests/agents/`, `tests/api/test_assistant.py`

Modify:
- `pyproject.toml`, `uv.lock`
- `app/services/llm_service.py`, `app/models/__init__.py`, `app/api/router.py`
- `tests/services/test_llm_service.py`
- docs

## Risks

| Risk | Mitigation |
|---|---|
| langgraph and langchain-core are large, fast-moving dependencies | Used only through `app/agents/graph.py` and `runner.py`; pinned via `uv.lock` |
| Keyword intents misroute | A wrong intent only narrows the context; `general` sends everything; 015 can replace the classifier |

## Checklist

- [x] Dependency, models, migration 0015, `alembic check`
- [x] Agents: state, intents, context, nodes, graph, runner
- [x] Services, schemas, routes
- [x] Tests (fakes only), ruff, pytest
- [x] Live check
- [x] Docs and handover

## Implementation decisions and deviations

- **Intent recorded early:** the classify node stores the intent on the run straight away
  (`agent_run_service.set_intent`). Found in the live check: a failed run showed no intent
  because it was only saved on success.
- **Failure summary:** `error_summary` is the error code only. Error messages could carry
  detail, and the run row must stay text-free.
- **Rollback before failing:** the runner rolls back before marking the run failed. llm_service
  has already committed its per-attempt audit, so only half-written node rows are dropped.
- **Tracing test:** a probe provider reads `get_tracing_context()` during the run, with
  `LANGSMITH_TRACING=true` set; tracing stays disabled.
- **Unexpected-error path:** the default fake providers have an empty script, so a test that
  forgets to script a reply fails loudly. That also exercises this path (500, run failed with
  `INTERNAL_ERROR`).

## Summary

`POST /assistant/chat` runs a LangGraph workflow:

```
classify_intent (keywords) → gather_context (sanitized sections) → answer (llm_service)
```

- **The answer:** validated as `AssistantAnswer`. It must cite only the context sections it was
  sent; anything else is an unsupported claim, which is retried and then falls back.
- **Storage:** conversations and messages are stored locally.
- **Runs:** every run records provider, model, prompt version, intent, status, and an audit row
  per step, with references and no text.
- **Failures:** a failure keeps the question and the failed run, and returns the provider error
  with a `run_id`.

## Architecture Notes

- The graph is compiled once. Session and providers arrive via `config["configurable"]`.
- Only the current question (sanitized) and the chosen context sections are sent. Conversation
  history, salaries, recruiters and contact details never are.
- `llm_service.generate_structured` gained `validation_context`, the hook output models use to
  check a reply against what was actually provided.
- No checkpointer. 014b pauses by writing approval rows and setting `awaiting_approval`; the
  status already exists.

## Database Changes

Migration `0015_agents`: `conversations`, `conversation_messages`, `agent_runs`,
`agent_audit_logs`. It round-trips down and up and passes `alembic check`.

## API Changes

New: `POST /assistant/chat`, `GET /assistant/conversations`,
`GET /assistant/conversations/{id}`, `GET /assistant/runs/{id}` (see api-spec.md).

## Frontend Changes

The assistant screen can:
- chat;
- list and reopen conversations;
- link each answer's `run_id` to its audit trail;
- show `sources` as "based on your skills/jobs/...".

A 503 carries a `run_id` detail.

## Test Results

- `tests/agents/test_intents_and_answer.py`: intent classification, word-start matching, the
  answer schema, rejection of unsupported sources, strict-compatible schema.
- `tests/api/test_assistant.py`:
  - auth;
  - the answer from context;
  - sanitization: masked email and phone, no salaries, no history;
  - continuing and listing conversations;
  - input validation and 404s;
  - the audit trail (order, references, no text);
  - an unsupported source falls back;
  - provider failure keeps the question and the failed run (with intent);
  - quota stops;
  - an unexpected error fails the run;
  - LangSmith tracing stays off.
- `tests/services/test_llm_service.py`: unchanged and passing with the new optional argument.
- Full suite: **632 passed**. ruff check, ruff format, and `alembic check` are clean.
- **Live check** (uvicorn on 127.0.0.1, scratch database, `GROQ_API_KEY` cleared, Ollama not
  running):
  - chat → 503 `PROVIDER_UNAVAILABLE` with `run_id` after about 5 s (Groq not configured, two
    Ollama attempts);
  - the run was `failed` with steps `run.started`, `classify_intent`, `gather_context`,
    `run.failed`;
  - the conversation was kept with one message;
  - 404 and 422 behaved.
- **Not verified:** no real LLM answer was generated.

## Future Work

- **014b:** career memory and approval pauses (resume as a linked run).
- **015:** specialised agents (they may replace the keyword classifier with routing to agents);
  confidence for runs.
- **Opt-in smoke test:** one that chats through a real provider when configured.
