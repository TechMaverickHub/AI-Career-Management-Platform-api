# AI Career Management Platform API — Architecture

## Stack

| Concern | Choice | Why |
|---|---|---|
| Language | Python 3.12 | Current; verify LangGraph, SQLAlchemy and Playwright compatibility before pinning |
| Packaging | **uv** (`pyproject.toml` + `uv.lock`) | Reproducible installs; `uv run` for every command |
| Web framework | FastAPI + Pydantic v2, served by Uvicorn | Typed contracts, OpenAPI for free |
| Database | SQLite locally; Postgres (Neon, `psycopg`) when hosted (task 022) | Local: single user, zero administration. Hosted: keeps working while the PC is off |
| ORM / migrations | SQLAlchemy 2.0 (sync) + Alembic (`render_as_batch=True`) | SQLite cannot `ALTER` most things; batch mode rewrites the table |
| Auth | JWT bearer (`PyJWT`), passwords hashed with `pwdlib[argon2]` | Fits a separate React client and the OpenAPI contract |
| HTTP client | `httpx` | Integrations and API tests |
| AI orchestration | LangGraph 1.3 (from task 014a), sync `StateGraph` with a TypedDict state; LangSmith tracing forced off; approval pauses are approval rows, not checkpoints (014a decision) | Typed state, parallel and sequential nodes, human approval pauses |
| LLM access | One OpenAI-compatible httpx adapter behind `LLMProvider`; Groq free plan (primary) and local Ollama (fallback), chosen in [task 013](tasks/013-llm-providers.md) | Replaceable providers; no SDKs; no paid provider registered |
| Browser automation | Playwright, owned by the separate Windows helper | The API never drives a browser inside a request |
| Scheduling | Locally Windows Task Scheduler running CLI jobs (`app/workflows/jobs.py`, `scripts/register-scheduled-tasks.ps1`; task 020). Hosted, a GitHub Actions cron calling `POST /scheduled-jobs/{job}/run` (task 022). Both use `execute_job` | Runs with or without the API, survives reboots, catches up missed runs, no in-process scheduler; hosted, the job runs on Render so no data passes through GitHub |
| Hosting | Render free web service from the `Dockerfile` (`render.yaml`), one Uvicorn worker, `TZ=Asia/Kolkata` (task 022) | Free, no card; sleeps after 15 idle minutes |
| Logging | stdlib `logging`, JSON formatter, redaction filter | Structured records with no secrets or personal data |
| Tests | pytest + FastAPI `TestClient` against a temporary SQLite file; the same suite against Postgres with `TEST_POSTGRES_URL` | Real SQL behaviour; no live LLM or network |
| Lint / format | ruff | One tool |

New dependencies need a one-line reason in the task doc that adds them. No Redis, Kafka,
Celery or Kubernetes without a demonstrated requirement.

## Layering

```
API        (app/api/v1/<module>.py)          -> HTTP, validation, auth dependency, envelope, call one service
Service    (app/services/<module>_service.py) -> business rules, workflows, transactions, orchestration
Repository (app/repositories/<module>_repository.py) -> SQLAlchemy queries only: filtering, pagination, persistence
Model      (app/models/<entity>.py)          -> SQLAlchemy table definitions
Schema     (app/schemas/<module>.py)         -> Pydantic request and response contracts
Integration(app/integrations/<x>/)           -> external systems behind small adapter interfaces
Agent      (app/agents/)                     -> LangGraph orchestration, structured output, audit, approval pauses
```

- Routes never touch the session or models directly and hold no business logic.
- Services own the transaction: commit on success, roll back before translating a database
  error. Repositories may `flush()` but never commit.
- Services receive repositories and adapters through FastAPI `Depends`; tests override them
  with `app.dependency_overrides`.
- Agents call services for data and actions; they never get raw SQL or filesystem access.
- LLM calls go through `app/integrations/llm/`; prompts live in `prompts/` (versioned files).

```mermaid
flowchart TB
    API["FastAPI API layer"] --> AUTH["Authentication"]
    API --> SERVICES["Business services"]
    SERVICES --> REPOS["Repositories"]
    REPOS --> DB[("SQLite")]
    SERVICES --> AGENTS["LangGraph orchestrator"]
    AGENTS --> PROVIDERS["LLM provider adapters"]
    SERVICES --> INTEGRATIONS["Telegram, GitHub, job sources"]
    AGENTS --> AUDIT["Audit logging"]
    SERVICES --> AUDIT
```

## Repository layout

The repo root is the backend root. Modules are created when their task begins, not up front.

```
app/
  main.py               App factory, router registration, exception handlers, CORS
  core/                 config (pydantic-settings), database, security (JWT, hashing),
                        exceptions + envelopes, logging (JSON, redaction), dependencies
  api/router.py         Mounts /api/v1
  api/v1/               One router per module (auth, dashboard, career_profile, ...)
  models/               SQLAlchemy models, one file per entity group
  schemas/              Pydantic schemas, one file per module
  repositories/         Database access
  services/             Business logic
  agents/               LangGraph: state, nodes, routing, orchestrator, specialised agents (P3)
  integrations/         llm/, github/, telegram/, jobs/, browser/, file_processing/
  workflows/            Scheduled workflows: daily report, weekly job refresh, backup, sync
  utils/                sanitization, scoring, deduplication, dates (only when used twice)
migrations/             Alembic
prompts/                Versioned prompt files, loaded by version id
tests/                  unit/, integration/, agents/, workflows/, e2e/
scripts/                Operator scripts (never imported by the app)
data/                   SQLite file and backups (git-ignored)
logs/                   Log files (git-ignored)
```

There is no catch-all `common` package. Shared code lives in `app/core/` or `app/utils/`.

## Response and error contracts

Every endpoint returns the envelope in [api-spec.md](api-spec.md), built by one helper in
`app/core/`. Exceptions derive from `AppError` and are translated by centralised handlers into
the error envelope, with safe messages (no stack traces, SQL or secrets).

Error categories: validation, database, provider, quota, integration, synchronisation
conflict, browser automation, authorization.

## Database conventions (SQLite and Postgres)

- SQLite: `PRAGMA foreign_keys=ON`, `journal_mode=WAL` and a busy timeout on every
  connection. Postgres: `pool_pre_ping` and `pool_recycle=300`, because Neon drops idle
  connections. Dialect differences live only in `app/core/database.py` and `migrations/env.py`.
- Identifiers are UUID4 strings generated in Python.
- Timestamps are timezone-aware UTC in code and stored as UTC; a custom column type
  restores `tzinfo` on read because SQLite drops it.
- Status fields are enums stored as `VARCHAR` with a `CHECK` constraint.
- Flexible metadata uses JSON columns.
- Details and per-table notes: [database.md](database.md).

## Security model

- Single user. Locally the API binds to `127.0.0.1`; hosted it is public behind Render's HTTPS
  with `/docs` off (`DOCS_ENABLED=false`). CORS allows only configured origins.
- `POST /scheduled-jobs/{job}/run` takes a machine token (`X-Job-Token` =
  `JOB_TRIGGER_TOKEN`, ≥ 32 characters, constant-time compare), not the user's JWT; without
  the setting it answers 403.
- `POST /auth/login` issues a 60-minute HS256 JWT carrying `sub`, `jti`, `iat`, `exp` and
  `ver` (the user's `token_version`). Every other endpoint except health requires it through
  `CurrentUser` (`app/core/dependencies.py`).
- Revocation: logout stores the `jti` in `revoked_tokens` until it expires; a password change
  increments `token_version`, which invalidates every older token at once.
- Passwords are hashed with argon2id. Failed logins are limited to 5 per username in 5
  minutes (in memory). Unknown usernames still run one argon2 check, so neither the response
  nor its timing says whether the username exists.
- The user is created by `python -m app.cli create-user`, never over HTTP. `app/cli.py` sits
  at the top of `app/` because it composes config, database and services.
- The app is built only by the factory (`uvicorn app.main:create_app --factory`): settings
  are required, so importing `app.main` must not build an app.
- Secrets (`JWT_SECRET_KEY`, provider keys) come from `.env` or Render's environment; the
  GitHub token is read from `GITHUB_SYNC_TOKEN` when set (hosted), else Windows Credential
  Manager.
- Logs are redacted: no passwords, tokens, contact details or full prompts.
- Agents have an explicit service-level permission set; no arbitrary SQL or file access.

## Data sanitization and sync boundary

`app/utils/sanitization.py` is the single gate before any text leaves the machine (LLM,
GitHub, Telegram). As built (task 004), `sanitize_text` masks emails (`[email]`), URLs
(`[url]`) and phone numbers of 10+ digits (`[phone]`); shorter numbers such as years and
salaries stay. It does not detect names; recruiter names are kept out by never sending
recruiter records, and AI tasks add their own checks. Structured records are sanitized by
choosing fields: `build_snapshot_content` leaves salaries out. Sensitive fields (`current_salary`, recruiter
contact details, resumes, screenshots, conversation history) are never part of a sanitized
record. GitHub and Telegram receive sanitized records only.

## Human approval

Sensitive actions are drafts with an approval record, never direct effects:
Naukri update, resume replacement or upload, application submission, recruiter message
sending, changes to verified skill records, material career-memory changes.

- API-side approvals are rows with an explicit decision, version and evidence.
- LangGraph workflows pause at these points (checkpoint) and resume on the decision.
- Telegram approvals verify the sender and chat id before being accepted.

## Naukri update workflow (P5, summary)

States: `DRAFT → VALIDATED → PENDING_APPROVAL → APPROVED → QUEUED → LOCAL_REVALIDATION →
READY_FOR_REVIEW → USER_SAVED → VERIFIED`, plus `REJECTED`, `EXPIRED`, `STALE`, `FAILED`,
`MANUAL_ACTION_REQUIRED`. At most one update per day; queue items have unique idempotency
keys; the local helper revalidates against the latest profile; outdated approvals need
reapproval; the helper fills content but never clicks Save; a CAPTCHA, OTP or unexpected
challenge stops the flow, preserves the queue and notifies the user.

## Job matching (P2, summary)

Deterministic scoring from structured features, normalised 0–100 per factor:
`overall_score = Σ factor_score × weight`. Initial weights: technical 35 %, experience 20 %,
role relevance 15 %, location 10 %, salary 10 %, company quality 10 % (configurable, stored
with a scoring model version). Missing salary or experience is handled explicitly and tracked
as `uncertainty`, separate from the score. The LLM writes the explanation only and may not
add unsupported skill evidence. Bands: 80–100 strong, 60–79 suitable, below 60 secondary;
stretch opportunities carry their own label.

## Agents (P3, summary)

One orchestrator plus specialised agents (profile, job discovery, job matching, resume,
skills, learning, recruiter, interview, career analytics). Deterministic operations stay in
services. Typed state: `conversation_id, user_id, task_id, intent, context_references,
agent_results, pending_approvals, validation_results, error_state, final_response`.
Policies: parallelise independent tasks, sequence dependent ones, retry transient failures,
validate structured output, audit every step, fall back to the secondary provider, return
partial results, never switch to a paid model.

## Reliability

- Retry only transient failures (timeouts, 429, 5xx) with bounded backoff; never retry
  validation failures blindly.
- Independent tasks continue when one fails; partial results are persisted.
- Approval queue items survive failures; a partial report is sent if a workflow cannot finish.
- Scheduled and synchronised work is idempotent (idempotency keys), so reruns never duplicate
  notifications or records.
- Failures are written to the audit log with a sanitized summary.

## Background workflows (P4–P6)

Cloud (GitHub Actions): daily job report, public job collection and normalisation, profile
recommendations from sanitized data, Telegram delivery, publishing the approved update queue.
Local (scheduler): startup sync, GitHub polling every 30 minutes, Chrome session checks, local
notifications, weekly backup, daily and weekly reports. The 09:30 IST schedule is 04:00 UTC;
GitHub schedule timing is not guaranteed.

## Observability

One JSON log line per request (method, path, status, duration, request id). Agent runs and
provider calls are recorded in `agent_runs` and `agent_audit_logs` with model, provider,
prompt version, outcome and a sanitized input/output reference, never the full text.

## Cross-cutting conventions

- **Config:** `app/core/config.py` (pydantic-settings) reads env and `.env`; `.env.example`
  lists every variable with a dummy value.
- **Pagination:** `page` / `page_size` (max 100) with totals in `meta`.
- **Versioning:** all routes under `/api/v1`.
- **Prompts:** versioned files in `prompts/`; the version id is stored with every AI output.
