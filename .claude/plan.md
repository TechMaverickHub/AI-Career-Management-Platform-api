# AI Career Management Platform API — Plan

Backend only. One feature per task file; each plan is written, then implemented straight away
([CLAUDE.md](CLAUDE.md)). Order of priority: **a stable, tested foundation first, then core
CRUD, then deterministic career intelligence, and only then AI orchestration and
integrations.** Agentic behaviour comes after the deterministic parts are shown to work.

```
P0 Foundation          001 setup → 002 database + Alembic → 003 auth
P1 Core APIs           004 career profile → 005 dashboard + audit log   <- FIRST DELIVERABLE
                       006 jobs + companies → 007 applications → 008 recruiters → 009 skills + evidence
                       010a learning → 010b interviews → 010c notifications
P2 Career intelligence 011 job matching engine → 012 profile optimizer (rules + approval states)
P3 AI                  013 LLM provider abstraction → 014 LangGraph core + audit → 015 specialised agents
P4 Integrations        016 job source adapters → 017 Telegram → 018 GitHub sync
P5 Browser support     019 Naukri update state machine + queue APIs
P6 Hardening           020 offline workflows, backup, security, full test pass
```

The first task delivery is **001–005**: a runnable FastAPI app, database and migrations,
authentication, the career profile API and the dashboard overview API. Do not start LangGraph
before 014.

## Milestone deliverables

| Phase | Deliverable |
|---|---|
| P0 | App starts; migrations run on an empty database; envelope, errors, logging, tests in place |
| P1 | Authenticated CRUD for profile, jobs, applications, recruiters, skills; dashboard returns consistent data |
| P2 | Deterministic job match scores with a stored model version; profile recommendations with an approval flow |
| P3 | Replaceable LLM providers; one validated LangGraph workflow with audit records and approval pauses |
| P4 | Telegram and GitHub adapters (mocked in tests); idempotent sync records; job source adapters |
| P5 | Naukri update state machine, queue APIs and screenshot verification records |
| P6 | Offline workflows, error recovery, backup, security review, full automated tests |

## Acceptance criteria (Backend MVP)

1. FastAPI starts locally.
2. Migrations execute on an empty database.
3. Authentication works.
4. Career profile CRUD works.
5. Dashboard APIs return consistent data.
6. Profile recommendations can be generated and approved.
7. Job records and match scores can be managed.
8. Applications can be tracked.
9. Skills can be stored with evidence.
10. AI provider adapters are replaceable.
11. LangGraph can execute a validated workflow.
12. Audit logs are recorded.
13. Synchronisation records are idempotent.
14. Sensitive information is sanitized before leaving the machine.
15. OpenAPI documents every available endpoint accurately.
16. Automated tests pass.

## Deliberately out of scope

| Deferred | Why |
|---|---|
| Redis, Kafka, Celery, Kubernetes, microservices | A modular monolith on SQLite is enough; add only for a demonstrated need |
| One autonomous agent per API operation | Deterministic work stays in plain services; agents only where an LLM adds measurable value |
| Paid LLM models, silent provider switching | Free tier only; a fallback never triggers paid usage |
| Bypassing logins, CAPTCHA or robots rules in job collection | Inaccessible listings are flagged for manual review |
| Automatic Naukri save, resume upload, application submission, recruiter messages | Always user-approved; the helper fills content but never clicks Save |
| Public exposure beyond the task-022 setup | Task 022 reviewed one hosted setup (Render + Neon, machine token for jobs, docs off); anything wider (multi-user, other hosts) needs its own review |
| Multi-user, roles, tenants | Single local user; `users` exists for authentication only |

## Open decisions

| Decision | Default until decided |
|---|---|
| Two free-tier LLM providers | **Decided in task 013:** Groq free plan (primary) and local Ollama (fallback); Gemini free tier and Cerebras rejected. Reasons in [the task doc](tasks/013-llm-providers.md) |
| Scheduler for local workflows | APScheduler in-process or Windows Task Scheduler; decide in task 020 |
| Job sources | Decided in task 016; start with manual JD import (task 006) |
| Exact Python and dependency versions | Python 3.12; pin in `pyproject.toml` after checking compatibility of LangGraph, SQLAlchemy and Playwright |

## Guardrails for every task

- Business logic in services, SQL in repositories, never in routes.
- Every endpoint uses the response and error envelopes and is documented in
  [api-spec.md](api-spec.md) and OpenAPI.
- AI output is validated before persistence; AI input is sanitized.
- Sensitive career actions create drafts that wait for approval.
- Schema changes only through Alembic revisions.
- Tests ship with the feature; no live LLM or network calls in the default test run.
