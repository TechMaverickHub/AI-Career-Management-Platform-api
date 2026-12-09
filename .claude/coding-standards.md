# AI Career Management Platform API — Coding Standards

Derived from [CLAUDE.md](CLAUDE.md) and [architecture.md](architecture.md). Enforced in review.

## Architecture
- **Routes** (`app/api/v1`) validate input, resolve dependencies, call one service function and
  return a response schema in the envelope. No queries, no business logic.
- **Services** hold business logic and own the transaction (`session.commit()` on success,
  `session.rollback()` before translating a database error). They call repositories and
  adapters.
- **Repositories** run SQLAlchemy queries only: filtering, sorting, pagination, persistence.
  They may `flush()` but never commit.
- Shared helpers live in `app/core/` (or `app/utils/` for pure helpers used in two places).
  Search before writing a helper; never create a parallel one.
- Keep functions under about 40 lines where practical. Type hints on every signature. Pydantic
  models for every request and response.

## Design principles (SOLID, applied pragmatically)

| Principle | How it applies here |
|---|---|
| **S** | Route = HTTP, service = rules, repository = SQL, adapter = one external system, agent = reasoning. A function does one thing |
| **O** | New job sources, LLM providers or scoring factors are **added** behind an existing interface and registered in one place, not by `if provider == ...` branches |
| **L** | Real and fake implementations of an interface honour the same inputs, outputs and errors. A fake that swallows errors is a bug |
| **I** | Small interfaces: `LLMProvider.generate/health_check`, `JobSourceAdapter.collect` |
| **D** | Services depend on interfaces injected with `Depends`; tests override them. Services never import a provider SDK, Telegram or GitHub client directly |

Guardrails:
- Introduce an interface only when there are, or will be in the current task, two
  implementations (real + fake counts).
- No abstract base classes, factories or generic repositories "for later". Prefer composition
  to inheritance; at most one level of inheritance.
- Do not abstract over SQLAlchemy; repositories are the database boundary.
- Do not create one agent per API operation. Deterministic work is a service.

## Code structure
- **DRY:** a business rule exists once, in the module that owns it.
- **Flat control flow:** guard clauses and early returns; at most two levels of nesting.
- **Abstract with care:** build for the current task; generalise on the second real use.
- Modules are created when their task starts; no empty placeholder files.

## Comments, naming and style
- PEP 8, enforced by `ruff check` and `ruff format` (line length 100).
- Descriptive names (`calculate_technical_fit`, `validate_recommendation`); booleans read as
  questions (`is_expired`, `has_evidence`).
- Each module starts with a one-to-three line docstring saying what it owns.
- Comment the **why** (a trade-off, a limit, a non-obvious rule), never the what.
- Scoring and state-transition functions document their formula or table in a short docstring.
- Names follow the domain: `career profile`, `recommendation`, `job`, `application`,
  `recruiter`, `skill evidence`, `approval`, `sync event`.

## Error handling
- Never a bare `except:` or an empty `except`. Catch the specific exception and handle it,
  translate it into an `AppError`, or let it propagate.
- Translate external errors at the adapter boundary (provider timeout → provider error) so
  services never see SDK exceptions.
- `except Exception` only in the global handler, the scheduler job wrapper and the agent
  runner, and it must `logger.exception(...)` first.
- Fail fast on bad input with Pydantic and guard clauses.
- Error responses never expose stack traces, SQL, secrets or file paths.

## Security
- Authentication is a dependency on every router except login and health.
- No secrets in code; read them from settings. `.env.example` lists every variable with a dummy
  value. Never log passwords, tokens, contact details, full prompts or resume text.
- Sanitize before any text leaves the machine, through `app/utils/sanitization.py` only.
- Record significant actions with `audit_service.record_event` in the same transaction as
  the change. Event type `<module>.<past-tense verb>`; `summary` is a fixed sentence written in
  code; `metadata` holds only ids, versions and sources. Never user text, usernames,
  salaries, contact details or secrets.
- Sensitive career actions create drafts that need an approval record. Never perform them
  directly from an agent or an endpoint.
- Rate limit login and other sensitive endpoints.
- Agents get explicit service-level permissions; no arbitrary SQL or filesystem access.
- Respect source terms, robots rules, logins and CAPTCHA in job collection; flag, do not bypass.

## API
- Every response uses the envelope from `app/core/`; errors use `AppError` subclasses. New
  codes go into [api-spec.md](api-spec.md).
- Limits are explicit in the schema (`page_size <= 100`, text length caps).
- Request schemas use `extra="forbid"`.
- Endpoint changes update [api-spec.md](api-spec.md) in the same task, and the OpenAPI summary,
  tags and error responses stay accurate.

## AI
- Prompts live in `prompts/`, versioned and loaded by id. Never inline prompt text in Python.
- Request structured output and validate it with a Pydantic model before use or persistence.
- A malformed reply is retried once, then becomes a provider error or a partial result; it is
  never stored unvalidated.
- Unsupported claims (skills without evidence, invented employers) are rejected by validation.
- Record every LLM call in the audit log: provider, model, prompt version, outcome, latency.
  No prompt or answer text by default.
- Never fall back to a paid model. Quota errors stop the call and are reported.
- Providers stay behind the adapter; agents contain no provider-specific logic.

## Data
- Schema changes only through models + Alembic revisions; `uv run alembic check` before
  handover.
- Never edit `data/*.db` by hand. Migrations must run on an empty database.
- Timestamps are UTC.

## Dependencies
- Add with `uv add <pkg>` (`uv add --dev <pkg>` for tooling); commit `pyproject.toml` and
  `uv.lock` together. Justify each new package in the task doc.

## Tests
- **Test by risk, not by coverage percentage:** scoring, state transitions, sanitization,
  validation of AI output, auth, approval rules, idempotency, failure paths.
- pytest, in `tests/` mirroring `app/`.
- Unit tests for pure logic need no database. Integration tests use a temporary SQLite file
  created from the Alembic migrations, with each test rolled back or isolated; use fixtures
  from `tests/conftest.py` (`client`, `auth_headers`), never hand-rolled tokens.
- LLM, Telegram, GitHub and job sources are replaced by fakes; no network or live AI call in
  the default run.
- Cover: happy path, unauthenticated access, validation errors, and failure paths.
- Agent tests check schema compliance, unsupported-claim rejection, evidence attribution,
  retry and fallback.
- Commands: `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .`.

## Never
- ❌ Placeholder implementations or `TODO` comments. Deferred work goes into a task file.
- ❌ Ignoring the existing architecture, or refactoring unrelated files.
- ❌ Changing working code unless required.
- ❌ Unnecessary packages or unused abstractions.
- ❌ Automatic Naukri save, resume upload, application submission or recruiter message.

## Workflow
One feature at a time. Plan in `.claude/tasks/NNN-*.md`, implement straight away (no approval
step), then update
the checklist and handover sections and [tasks.md](tasks.md).

## Version control
- `main` is releasable; `dev` is the integration branch. Each task gets a short-lived branch
  off `dev` named `task/NNN-short-name`, merged back through a small, focused PR.
- One task per PR. Unrelated fixes go in their own PR or a new task file.
- Commit messages: imperative summary under ~70 chars with a type prefix (`feat:`, `fix:`,
  `refactor:`, `test:`, `docs:`, `chore:`), then a body explaining why.
- Commit `pyproject.toml` and `uv.lock` together; commit migrations with their model change.

## Refactoring
- Refactor only code touched by the current task, or as its own task. Never mix a
  refactor with a behaviour change in the same commit.
- Small cleanups go into the task doc's "Future improvements"; plan a cleanup task after every
  few feature tasks.
