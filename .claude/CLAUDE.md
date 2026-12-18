# Plan & Implement Workflow

## Before Starting Any Work

Always plan first, in the task file (do not use the interactive Plan Mode: it waits for an
approval this project does not require).

1. Understand the requested feature.
2. Break the work into the smallest possible MVP.
3. Think through architecture before writing code.
4. Research unfamiliar APIs, libraries, or best practices when necessary.
5. Prefer official documentation over blogs.
6. Avoid over-engineering. Build the simplest solution that satisfies the requirements.

---

## Planning

For every non-trivial task:

- Create a new task file inside

.claude/tasks/

using sequential numbering.

Example

.claude/tasks/001-project-setup.md

Each task document should include:

- Goal
- Scope
- Assumptions
- Architecture decisions
- Files to modify
- Step-by-step implementation plan
- Risks
- Future improvements
- Checklist

Once the plan is written, **start implementing immediately**, in the same turn. No approval
or review step is required before, during or after implementation.

---

## During Implementation

After completing each task:

- Update the checklist
- Record implementation decisions
- Document any deviations from the original plan
- List all modified files
- Explain why each change was made

If new work is discovered:

- If it is needed to meet the task's goal, do it and record it as a deviation in the task
  document.
- Otherwise, add it to the task document's "Future improvements" (or a new row in
  [tasks.md](tasks.md)) instead of expanding the task.

---

## Handover

Every completed task document should contain:

### Summary

A concise summary of what was implemented.

### Architecture Notes

Important design decisions.

### Database Changes

Schema changes and migrations.

### API Changes

Endpoints added or modified.

### Frontend Changes

Contract changes the React frontend or another client must pick up, or "none".

### Test Results

Tests added and their result.

### Future Work

Suggested improvements.

This project should always be understandable by another engineer without additional explanation.

# Implementation Rules

Always implement one feature at a time.

Never implement multiple unrelated features in one response.

Complete one phase before moving to the next ([plan.md](plan.md)).

Before writing code, the task document records:

- The approach.
- Edge cases.
- Security concerns.
- Tradeoffs.

After writing code:

- Write the tests and run them, with ruff.
- Fill in the task document's checklist and handover: what changed and why.
- Summarise the result. Do not wait for approval before the next step of the same task.

# Code Quality Rules

Never duplicate business logic.

Prefer composition over inheritance.

Business logic belongs in services.

Routes should only:

- validate input
- call services
- return responses

Repositories should only access the database.

Keep functions under 40 lines where practical.

Prefer readability over cleverness.

Avoid premature optimization.

Add short comments that explain *why*, not *what*.

Follow SOLID pragmatically: single responsibility per function/module, services depend on
small interfaces injected via `Depends`, new strategies are added rather than branched in.
Introduce an abstraction only when a second implementation exists (a test fake counts).

Use guard clauses and early returns; no more than two levels of nesting.

Use descriptive names and PEP 8 (enforced by ruff).

Never write a bare or empty `except`; catch specific exceptions and translate external
errors at the adapter boundary.

Test by risk (scoring, state transitions, sanitization, AI output validation, auth, approvals,
idempotency, failure paths), not for a coverage number.

Keep PRs small: one task per branch (`task/NNN-name` off `dev`), conventional commit
messages, no refactors mixed with behaviour changes.

Full details: [coding-standards.md](coding-standards.md).

# Never Do These

❌ Never generate placeholder implementations.

❌ Never leave TODO comments.

❌ Never ignore existing architecture.

❌ Never hardcode secrets.

❌ Never create duplicate utilities.

❌ Never install unnecessary packages.

❌ Never refactor unrelated files.

❌ Never change working code unless required.

❌ Never invent an external integration capability.

❌ Never click, save or submit anything on Naukri, upload a resume, submit an application or
send a recruiter message automatically.

❌ Never send personal contact details, recruiter details, resumes, screenshots or private
conversations to an LLM provider or to GitHub.

# AI Project Rules

When implementing AI features:

- Keep prompts in `prompts/`, versioned. Never hardcode prompts inside source code.
- Always use structured JSON outputs.
- Validate AI responses before using or saving them; reject unsupported claims.
- Use sanitized inputs only, through `app/utils/sanitization.py`.
- Keep providers behind the `LLMProvider` interface; no provider-specific logic in agents.
- Never fall back to a paid model.
- Pause LangGraph workflows before every sensitive action and wait for approval.
- Log AI requests and errors in the audit log (metadata only, no prompt text by default).
- Use ordinary services for deterministic work; agents only where an LLM adds measurable value.
- Job match scores come from deterministic scoring; the LLM explains, it does not score.

# Testing Rules

- Write tests alongside functionality.
- No live LLM, Telegram, GitHub or network calls in the default test run.
- Agent changes need schema-compliance and unsupported-claim tests.

## Project Context

Before starting any implementation:

1. Read .claude/PROJECT.md
2. Read .claude/architecture.md
3. Read .claude/api-spec.md
4. Read .claude/database.md
5. Read .claude/tasks.md
6. Read .claude/plan.md
7. Read .claude/coding-standards.md
8. Read .claude/UI.md
These files define the current project requirements.

Do not assume requirements that are not documented.

## Commands

- Install: `uv sync`
- Run API: `uv run uvicorn app.main:create_app --factory --reload --host 127.0.0.1`
- Migrate: `uv run alembic upgrade head`
- Check migrations: `uv run alembic check`
- Create the user: `uv run python -m app.cli create-user --username <name>`
- Scheduled jobs (020): `uv run python -m app.cli <job>` with `send-reminders`, `collect-jobs`,
  `telegram-deliver`, `telegram-poll`, `github-sync`, `backup`; registered by
  `scripts/register-scheduled-tasks.ps1` (the user runs it)
- Copy the database (022): `uv run python -m app.cli copy-database` (target URL prompted)
- Hosted (022): Render + Neon + GitHub Actions; see README "Hosting" and
  `.claude/tasks/022-hosted-neon-render.md`
- Test: `uv run pytest -q`; against Postgres: set `TEST_POSTGRES_URL` to a server's admin URL
- Lint: `uv run ruff check .` and `uv run ruff format --check .`
