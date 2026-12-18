# AI Career Management Platform API — Task Index

Task files live in `.claude/tasks/`, numbered in sequence. Each is planned in its file and then
implemented straight away, with no approval step ([CLAUDE.md](CLAUDE.md)). Only the next task has a written plan; later rows
are the intended order and get their own task file when they come up.

| # | Task | Modules | Phase | Status |
|---|---|---|---|---|
| 001 | [Project setup: uv, FastAPI skeleton, config, logging, response and error envelopes, health, test harness](tasks/001-project-setup.md) | core, api | P0 | ✅ Done; 12 tests passed; app starts, health + envelopes + JSON logs |
| 002 | [Database: SQLAlchemy 2.0 base, SQLite pragmas, Alembic, session dependency](tasks/002-database-alembic.md) | core, models | P0 | ✅ Done; 20 tests passed; SQLite + Alembic baseline 0001, health checks the database |
| 003 | [Auth: `users`, JWT login/logout/me/change-password, password hashing, user bootstrap CLI](tasks/003-auth.md) | auth, core | P0 | ✅ Done; 52 tests passed; JWT login with revocation, rate limit, CLI user |
| 004 | [Career profile: `career_profiles`, `profile_snapshots`, get/put/import/snapshots](tasks/004-career-profile.md) | career_profile | P1 | ✅ Done; 86 tests passed; profile API, sanitized snapshots, pagination |
| 005 | [Dashboard overview/activity/health and the audit log foundation](tasks/005-dashboard-audit.md) | dashboard, audit | P1 | ✅ Done; 100 tests passed; audit events, dashboard overview/activity/health |
| 006 | [Jobs and companies: manual JD import, search, details](tasks/006-jobs-companies.md) | jobs | P1 | ✅ Done; 156 tests passed; dedup by URL and content, search, details |
| 007 | [Applications CRUD](tasks/007-applications.md) | applications | P1 | ✅ Done; 261 tests passed; CRUD, status lifecycle, job status sync |
| 008 | [Recruiters and interactions](tasks/008-recruiters.md) | recruiters | P1 | ✅ Done; 308 tests passed; recruiters, interaction history, private data kept out of audit |
| 009 | [Skills and skill evidence](tasks/009-skills.md) | skills | P1 | ✅ Done; 351 tests passed; skills, evidence, verified skills protected with `APPROVAL_REQUIRED` |
| 010a | [Learning activities](tasks/010a-learning-activities.md) (split from 010: one feature per task) | learning | P1 | ✅ Done; 388 tests passed; activities with progress, completion in step with status |
| 010b | [Interviews](tasks/010b-interviews.md) | interviews | P1 | ✅ Done; 425 tests passed; interviews per application, one per round, cascade with the application |
| 010c | [Notifications (in-app)](tasks/010c-notifications.md) | notifications | P1 | ✅ Done; 439 tests passed; in-app notifications, mark read, idempotent reminder job (`send-reminders`) |
| 011 | [Deterministic job matching engine and scores](tasks/011-job-matching.md) | jobs, utils | P2 | ✅ Done; 517 tests passed; scoring model 1.0, evaluate, recommendations, `min_score` and `match_score` sort |
| 012 | [Profile optimizer: recommendations, approvals, update queue states; the approval path for verified-skill changes](tasks/012-profile-optimizer.md) | profile_optimizer | P2 | ✅ Done; 544 tests passed; evidence-only rules `rules-1.0` (key skills, headline, missing fields), approve/reject/edit, one queued update per day, verified-skill drafts |
| 013 | [LLM provider abstraction, free-tier providers, structured output validation; `GET/PATCH /settings`, `/settings/providers`](tasks/013-llm-providers.md) | integrations/llm | P3 | ✅ Done; 601 tests passed; Groq (primary) + Ollama (fallback), `llm_service.generate_structured`, versioned prompts, provider settings and live status |
| 014a | [LangGraph core: typed state, the assistant workflow, agent runs and audit, conversations; `assistant/chat`, `conversations`, `runs/{id}`](tasks/014a-langgraph-core.md) | agents | P3 | ✅ Done; 632 tests passed; langgraph 1.3.3, deterministic intents, sanitized context, validated cited answers |
| 014b | [Career memory (`GET/PATCH assistant/memory`) and the approval pause for material memory changes (approval rows; resume as a linked run)](tasks/014b-career-memory.md) | agents | P3 | ✅ Done; 659 tests passed; assistant-proposed memories with quote check, pause/resume runs, decision handler table |
| 015 | Specialised agents, split into 015a–015e (one per LLM feature) | agents | P3 | ✅ Done (015a–015e) |
| 015a | [Match explanation on request (`POST jobs/{id}/explain`; the LLM never changes the score)](tasks/015a-match-explanation.md) | agents | P3 | ✅ Done; 676 tests passed; cited-skill and number checks, shared agent execution |
| 015b | [Learning roadmap (`GET learning/roadmap`, `POST learning/roadmap/generate`, adopt items)](tasks/015b-learning-roadmap.md) | agents | P3 | ✅ Done; 699 tests passed; deterministic gaps, gap-only items, adopt endpoint |
| 015c | [Interview preparation (`POST interviews/{id}/prepare`, `GET interviews/{id}/preparation`)](tasks/015c-interview-prep.md) | agents | P3 | ✅ Done; 716 tests passed; notes never sent, skill-grounded focus areas, stored |
| 015d | [Alternative profile-optimizer suggestion (`POST profile-optimizer/recommendations/{id}/alternative`)](tasks/015d-optimizer-alternative.md) | agents | P3 | ✅ Done; 734 tests passed; same evidence rules as rules-1.0, supersedes the pending one |
| 015e | [Recruiter-interaction actions (`extracted_actions`, `confirmation_status`, confirm/dismiss)](tasks/015e-recruiter-actions.md) | agents | P3 | ✅ Done; 759 tests passed; local rules only (private messages never reach an LLM) |
| 016 | Job source adapters, deduplication, archiving | integrations/jobs | P4 | ✅ Done ([016](tasks/016-job-sources.md)) |
| 017 | Telegram adapter with sender verification; delivering notifications must sanitize their text (company and role names, see 010c) | integrations/telegram | P4 | ✅ Done ([017](tasks/017-telegram.md)) |
| 018 | GitHub synchronisation, idempotent sync events, conflict resolution | synchronization | P4 | ✅ Done ([018](tasks/018-github-sync.md)) |
| 019 | Naukri update state machine, queue APIs, screenshot verification records | profile_optimizer | P5 | ✅ Done ([019](tasks/019-naukri-update-queue.md)) |
| 020 | Hardening: offline workflows, error recovery, backup, security review; scheduling (APScheduler or Task Scheduler), including the `send-reminders` job from 010c | all | P6 | ✅ Done ([020](tasks/020-hardening.md)) |
| 022 | [Host online: Render (API, Docker) + Neon (Postgres) + GitHub Actions (schedule); `scheduled-jobs/{job}/run`, `copy-database`](tasks/022-hosted-neon-render.md) | core, workflows, deploy | — | ✅ Done; 934 tests on SQLite, 933 + 1 skip on Postgres; Docker image smoke-tested; migration `0024` (audit step numbers) |
| 021 | [Test suite speed: migrated template database per session, cheap argon2 in tests](tasks/021-test-speed.md) | tests | — | ✅ Done; 261 tests in about 13–19 s (was 52–61 s on the same machine); merged after 010c: 439 tests in 37 s (was 104 s) |

The first delivery (001–005, see [plan.md](plan.md)) is complete: the frontend can start on
auth, profile and dashboard. Phase P1 (core APIs) is complete with 010c. Next: task 012
(profile optimizer): plan, then implement.
Status legend: 📝 plan written, 🔨 in progress, ✅ done (with test count and a one-line result).
