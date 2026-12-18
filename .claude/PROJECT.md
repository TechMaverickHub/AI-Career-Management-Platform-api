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
4. **Local or hosted.** The app works locally on Windows (SQLite), or hosted on Render with a
   Neon Postgres database so it keeps running while the PC is off (task 022). GitHub and
   Telegram still receive only sanitized records.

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

- **Low cost.** Locally one Windows machine with SQLite; hosted, free tiers only (Render web
  service, Neon Postgres, GitHub Actions). No Redis, Kafka, Celery or Kubernetes. LLM calls
  use free-tier providers only and never fall back to a paid model.
- **Privacy.** Personal contact details, recruiter contact details, original resumes,
  screenshots and private conversations stay in the app's own database: the local SQLite file,
  or, hosted, Neon (the user's decision in task 022). They are never sent to an LLM, to GitHub
  or to Telegram; only sanitized content is.
- **Binding.** Locally the API binds to `127.0.0.1`. The hosted instance is public behind
  Render's HTTPS, with the controls reviewed in task 022.
- **No secrets in the repo.** Everything comes from `.env` (see `.env.example`), or on Render
  from its secret environment variables; locally GitHub tokens live in Windows Credential
  Manager.
- **Honest scope.** Do not invent integration capabilities. The backend coordinates browser
  automation through states and queues; it does not drive the user's browser from an API
  request, and it never clicks Save on Naukri.
