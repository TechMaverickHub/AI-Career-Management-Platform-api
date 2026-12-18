# 022: Host the API online: Render (API) + Neon (Postgres) + GitHub Actions (schedule)

Status: ✅ Done (code); deploying to Render/Neon/GitHub is the user's step (README "Hosting").

## Goal

The app keeps working while the user's PC is off. The API runs on Render's free web service,
the database is Neon's free Postgres, and GitHub Actions starts the scheduled jobs on a cron.
Local development and the default test run keep using SQLite.

## Decisions (made by the user in chat, 2026-12-18)

| Question | Choice | Rejected |
|---|---|---|
| API host | **Render free web service** (no card; sleeps after 15 min idle, ~1 min wake) | Google Cloud Run (needs a billing account), Koyeb |
| Database | **Neon free Postgres** (1 GB, 100 CU-hours per project per month) | Render free Postgres (expires after 30 days) |
| Scheduled jobs | **GitHub Actions cron calls a token-protected API endpoint**; the job runs on Render against Neon | Actions running the CLI against Neon: personal data (recruiters, salaries) would pass through GitHub's runners, against PROJECT.md's privacy rule |
| Existing data | **Copy `data/career.db` into Neon** with a verified one-off command | Start empty |

## Scope

1. Postgres support next to SQLite: `psycopg` driver, dialect-aware engine, `postgres://`
   URLs normalised, Alembic's SQLite-only foreign-key check skipped on Postgres.
2. `POST /api/v1/scheduled-jobs/{job}/run`, authenticated by `X-Job-Token`
   (`JOB_TRIGGER_TOKEN`, ≥ 32 chars, compared in constant time). It runs the same job table as
   the CLI (`app/workflows/jobs.py`), audited the same way.
3. `python -m app.cli copy-database`: copies every table from `DATABASE_URL` into a target
   database (URL prompted, never an argument), migrated to head first, refused if the target
   holds data; row counts are compared. The same command copies Neon back into a local
   SQLite file, which is the backup for the hosted database.
4. GitHub token from an optional `GITHUB_SYNC_TOKEN` setting (not `GITHUB_TOKEN`, which many tools already set) (Render secret), falling back to
   Windows Credential Manager locally.
5. `DOCS_ENABLED` (default true) so the public instance can hide `/docs` and `/openapi.json`.
6. Deployment files: `Dockerfile`, `.dockerignore`, `render.yaml`,
   `.github/workflows/scheduled-jobs.yml`.
7. Tests can run against Postgres (opt-in `TEST_POSTGRES_URL`); docs updated.

Out of scope: Telegram webhooks (polling is now hourly, see Risks), a paid always-on instance,
multi-user, IP-based rate limiting.

## Assumptions

- Python 3.12 in a Docker image is the most predictable build on Render (no reliance on
  Render's native Python detecting uv).
- Machine-local time matters (`date.today()` in applications, the local day of the Naukri
  queue): the container sets `TZ=Asia/Kolkata`, the user's zone (09:30 IST in architecture.md).
- The GitHub repository may be private: Actions has 2,000 free minutes a month, so the
  schedule stays hourly at most.
- Ollama (local) is unreachable from Render; hosted LLM calls use Groq only, and the fallback
  reports the provider as unavailable, as it already does when Ollama is down.

## Architecture decisions

- **One job runner, two triggers.** `run_job` (CLI) and the endpoint both call
  `execute_job(name, settings, session_factory) -> JobOutcome`; the CLI builds its own engine,
  the endpoint uses the app's. No job logic is duplicated.
- **The job endpoint is not a user endpoint.** It takes a machine token, not the user's JWT:
  Actions should not hold the user's password, and JWTs expire in 60 minutes. The route is
  disabled (403) when no token is configured, which is the local default.
- **Dialect branches only in `app/core/database.py` and `migrations/env.py`.** SQLite gets its
  pragmas; Postgres gets `pool_pre_ping` and a short `pool_recycle`, because Neon suspends
  idle compute and drops connections.
- **Copy, not dump.** The copy uses the app's SQLAlchemy tables, so types (UTC datetimes,
  JSON, booleans) convert the same way the app reads and writes them, in both directions.
  Self-referencing foreign keys (`agent_runs.resumed_from_run_id`) are inserted as null and
  set afterwards, because Postgres checks each row as it is inserted.
- **Wake, then run.** The workflow first polls `GET /health` until Render's instance is up,
  then POSTs each job once. A failed job is not retried by curl (it is idempotent, but the
  next scheduled run is the retry, as in task 020).

## Schedule (UTC; IST = UTC + 5:30)

| Job | Cron | When in IST | Condition |
|---|---|---|---|
| `send-reminders`, then `telegram-deliver` | `0 4 * * *` | 09:30 daily | Telegram step only if repo variable `TELEGRAM_ENABLED=true` |
| `collect-jobs` | `30 3 * * 1` | 09:00 Mondays | always |
| `telegram-poll`, `github-sync` | `15 * * * *` | hourly | each only if its repo variable is `true` |
| `backup` | not scheduled | | the hosted database is backed up by `copy-database` to a local file, run by the user |

Rough budget: 744 hourly runs × ~2 billed minutes ≈ 1,500 of the 2,000 free Actions minutes
in a private repository; Render runs ~15 minutes per wake ≈ 190 of 750 free instance hours.

## Edge cases

- Unknown job name → 422 (path parameter is an enum of the job names).
- Missing or wrong `X-Job-Token` → 401; token not configured → 403 `JOB_TRIGGER_DISABLED`.
- A job that fails → 500 `JOB_FAILED` with the job's own error code in `details`; audited
  `job.failed` exactly as from the CLI.
- `backup` on Postgres → fails with the existing "Only a SQLite database file" message.
- Copy: source behind head, target not empty, or row counts differ → refused / rolled back,
  nothing half-written (one transaction on the target).
- `postgres://` and `postgresql://` URLs (Neon's format) → `postgresql+psycopg://`.
- Neon closes idle connections → `pool_pre_ping` reconnects.

## Security

- The API becomes public. Render terminates HTTPS. Every route except health and login
  already requires the JWT; the job route requires its own token. `/docs` and
  `/openapi.json` can be turned off (`DOCS_ENABLED=false`, set in `render.yaml`).
- Secrets live in Render environment variables and GitHub Actions secrets, never in the repo.
  `render.yaml` declares them `sync: false` (entered in the dashboard).
- The job token is compared with `secrets.compare_digest` and must be ≥ 32 characters.
- Personal data now lives at Neon (database) and passes through Render (API). This is the
  user's decision; PROJECT.md is updated to say so. GitHub still receives only sanitized
  records and, for the schedule, nothing but job names and HTTP status codes.
- One Uvicorn worker: the login rate limiter and the collection lock are in memory.
- Login limiting is per username only; a public instance can be made to spend CPU on argon2
  (Future work).

## Tradeoffs

- Free Render sleeps: the first request after 15 idle minutes takes about a minute. The React
  client should show a "waking up" state for that (frontend change).
- Telegram commands are now handled within an hour, not 5 minutes.
- Running migrations on every start costs a second; Render's free tier has no pre-deploy step.

## Files to modify

- `pyproject.toml`, `uv.lock` (`psycopg[binary]`: the Postgres driver SQLAlchemy needs)
- `app/core/config.py`, `app/core/database.py`, `migrations/env.py`
- `app/workflows/jobs.py`, `app/cli.py`, `app/api/v1/scheduled_jobs.py`, `app/api/router.py`,
  `app/core/dependencies.py`, `app/main.py`
- `app/integrations/github/client.py`
- `app/services/database_copy_service.py` (new)
- `Dockerfile`, `.dockerignore`, `render.yaml`, `.github/workflows/scheduled-jobs.yml` (new)
- `tests/conftest.py` and new tests
- Docs: README, `.env.example`, CLAUDE.md commands, PROJECT.md, architecture.md, plan.md,
  api-spec.md, database.md, security-review.md, tasks.md

## Implementation plan

1. Driver + engine + URL normalisation + env.py; run the suite on SQLite and on a local
   Postgres container.
2. `execute_job` refactor; job endpoint with token dependency; tests.
3. Copy service and CLI command; tests (SQLite→SQLite by default, SQLite→Postgres opt-in).
4. GitHub token setting, docs toggle; tests.
5. Dockerfile, render.yaml, Actions workflow; build the image locally.
6. Docs and handover.

## Risks

- Postgres enforces `VARCHAR` lengths and compares strings case-sensitively; SQLite does
  neither. The full suite on Postgres is the check.
- Free-tier terms (Render hours, Neon limits, Actions minutes) change; the numbers above were
  checked on 2026-12-18.
- GitHub cron is best-effort and can be late by minutes or skip under load.

## Future improvements

- Telegram webhook instead of polling, so commands land at once and the hourly poll goes.
- IP-based limit on `auth/login` for the public instance.
- A scheduled encrypted off-site backup of Neon that does not pass plaintext through GitHub.

## Checklist

- [x] Postgres support (driver, engine, URL, env.py)
- [x] Suite passes on SQLite and on Postgres
- [x] Job endpoint + shared runner
- [x] copy-database command
- [x] GitHub token setting, docs toggle
- [x] Dockerfile, render.yaml, Actions workflow
- [x] Docs and handover

## Deviations from the plan

1. **Migration `0024_agent_audit_log_steps` (needed for the goal).** The Postgres run showed
   `agent_runs.audit_logs` ordered by `timestamp, rowid`; Postgres has no `rowid`, so every
   run detail failed. Each audit row now has `step` (1, 2, ... per run, unique with the run),
   set by `agent_run_service.log` via `agent_runs_repository.next_step`. The migration
   numbers existing rows in the old order (timestamp, then rowid on SQLite; id elsewhere).
2. **`GITHUB_SYNC_TOKEN`, not `GITHUB_TOKEN`.** Many developers already export
   `GITHUB_TOKEN` for other tools; pydantic-settings would have picked it up as the sync token.
3. **Test fixes found by the slower Postgres run:** a Telegram test computed "5 minutes from
   now" at collection time and went stale in a 6-minute run (now computed when the test runs);
   the SQLite `backup` job test is skipped on Postgres.
4. Leftover files from a discarded earlier attempt (a Linux-server setup) were deleted at the
   user's request before this task began.

## Handover

### Summary

The API can run on Render's free tier with Neon Postgres while the PC is off. Postgres works
next to SQLite with no schema fork, GitHub Actions starts the scheduled jobs through a
token-protected endpoint that runs the same job runner as the CLI, and `copy-database` moves
the local data into Neon (and backs Neon up into a local file).

### Architecture Notes

- Dialect differences live only in `app/core/database.py` (SQLite pragmas vs Postgres
  `pool_pre_ping`/`pool_recycle`) and `migrations/env.py` (SQLite-only FK check).
- `app/workflows/jobs.py::execute_job` is the one runner; `run_job` (CLI) and
  `POST /scheduled-jobs/{job}/run` are thin triggers.
- `app/services/database_copy_service.py` copies through the app's table definitions, so type
  conversions are the app's own; self-referencing FKs are inserted null then set.
- Container: `python:3.12-slim` + uv 0.9.7, non-root, `TZ=Asia/Kolkata`, migrations on start,
  one worker.

### Database Changes

- `0024_agent_audit_log_steps`: `agent_audit_logs.step INT NOT NULL`, unique
  `(agent_run_id, step)`, backfilled. Downgrade drops both. Apply locally with
  `uv run alembic upgrade head` (back up `data/career.db` first).
- Postgres supported for every existing migration (tested upgrade on Postgres 17).

### API Changes

- New `POST /api/v1/scheduled-jobs/{job}/run` (`X-Job-Token`), codes `JOB_FAILED`,
  `JOB_TRIGGER_DISABLED`.
- `/docs`, `/redoc`, `/openapi.json` return 404 when `DOCS_ENABLED=false`.
- New settings: `DOCS_ENABLED`, `JOB_TRIGGER_TOKEN`, `GITHUB_SYNC_TOKEN`; `DATABASE_URL`
  accepts Neon's `postgresql://` form.

### Frontend Changes

- The hosted base URL is `https://<service>.onrender.com/api/v1`; its origin must be in
  `CORS_ALLOWED_ORIGINS` on Render.
- After 15 idle minutes the first request takes about a minute (Render waking up): the client
  should allow a long timeout or show a "waking up" state and retry `GET /health`.
- No response shape changed. Agent run detail lists steps in the same order as before.

### Test Results

- New: `tests/api/test_scheduled_jobs.py` (token missing/wrong/JWT, disabled, unknown job,
  success and failure audited, docs off), `tests/services/test_database_copy_service.py`
  (both directions, self-referencing rows, UTC datetimes, refusals, CLI prompt),
  `tests/core/test_config.py` (URL normalisation, short job token),
  `tests/integrations/test_github_client.py` (hosted token precedence),
  `tests/migrations/test_migrations.py` (0024 numbering keeps insertion order).
- `uv run pytest -q`: **934 passed** (SQLite).
- `TEST_POSTGRES_URL=... uv run pytest -q` against Postgres 17 in Docker: **933 passed,
  1 skipped** (the SQLite backup job).
- `ruff check` and `ruff format --check`: clean. `alembic check` on a fresh migrated
  database: clean (the user's own `data/career.db` still needs `upgrade head` for 0024).
- Docker image built and run against Postgres: migrations on start, `/health` ok, `/docs`
  404, job endpoint 200 with the token and 401 without, container clock in IST.

### Future Work

- Telegram webhook instead of hourly polling.
- IP-based limit on `auth/login` for the public instance.
- A scheduled, encrypted off-site backup of Neon.
- Run the Postgres suite in CI (a GitHub Actions service container) so dialect bugs like the
  `rowid` one are caught on every change.
