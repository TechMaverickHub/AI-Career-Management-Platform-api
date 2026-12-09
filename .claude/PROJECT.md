# AI Career Management Platform — Project Context

A personal, single-user, AI-assisted career management platform. It tracks the user's career
profile, evaluates and improves their Naukri profile, discovers and scores jobs, tracks
applications, recruiters, skills, learning and interviews, and offers an AI career assistant.

The AI proposes; **the user decides**. Every sensitive career action (Naukri update, resume
upload, application submission, recruiter message, verified-skill change, material memory
change) is a draft that waits for explicit approval.

## Problems it solves

1. **One place for the job search.** Profile, jobs, applications, recruiters, skills,
   learning and interviews live in one local database instead of spreadsheets and chats.
2. **Explainable job matching.** Match scores come from deterministic, configurable scoring
   over structured features. The LLM only writes the explanation; it never assigns the score.
3. **Safe AI assistance.** AI output is validated before it is stored, built from sanitized
   input only, traced in an audit log, and never acts on the user's behalf without approval.
4. **Offline-first operation.** The app works locally on Windows; cloud pieces (GitHub
   Actions, Telegram) exchange only sanitized records through explicit synchronisation.

## This repo: `AI-Career-Management-Platform-api`

**Scope = the FastAPI backend only**: API, services, repositories, database, LangGraph agents,
integration adapters, workflows. No UI lives here (see [UI.md](UI.md)). The React frontend and
the Windows browser-automation helper (Playwright) are separate clients of this API.

The repo root is the backend root (`app/`, `migrations/`, `tests/`, ...).

## Current focus

Backend Phase 0 (foundation) plus the minimum Phase 1: a runnable FastAPI app, SQLite and
Alembic, authentication, the career profile API and the dashboard overview API. **No advanced
LangGraph agents yet.** See [plan.md](plan.md) and [tasks.md](tasks.md).

## Sources of truth

| What | Where |
|---|---|
| Requirements | The "Backend Technical Specification" the project started from, distilled into [plan.md](plan.md), [architecture.md](architecture.md) and [api-spec.md](api-spec.md) |
| As-built API contract | Live OpenAPI at `/openapi.json` (Swagger UI at `/docs`) and [api-spec.md](api-spec.md) |
| Schema | SQLAlchemy models + Alembic revisions, described in [database.md](database.md) |
| Work history and decisions | [tasks.md](tasks.md) and `.claude/tasks/NNN-*.md` |

When code and docs disagree, the code plus the task docs describe what exists.

## Constraints

- **Local and low cost.** Runs on one Windows machine. SQLite, no Redis, Kafka, Celery or
  Kubernetes. LLM calls use free-tier providers only and never fall back to a paid model.
- **Privacy.** Personal contact details, recruiter contact details, original resumes,
  screenshots and private conversations never leave the machine. Only sanitized content is
  sent to an LLM or to GitHub.
- **Local binding.** The API binds to `127.0.0.1`. Exposing it publicly needs a separately
  reviewed security design.
- **No secrets in the repo.** Everything comes from `.env` (see `.env.example`); GitHub tokens
  live in Windows Credential Manager.
- **Honest scope.** Do not invent integration capabilities. The backend coordinates browser
  automation through states and queues; it does not drive the user's browser from an API
  request, and it never clicks Save on Naukri.
