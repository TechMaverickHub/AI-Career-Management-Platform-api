# AI Career Management Platform API

FastAPI backend for a personal AI career management platform. It is a single-user modular
monolith that runs locally on SQLite, or hosted on Render with a Neon Postgres database
(see [Hosting](#hosting-render--neon)). Project context, architecture and the task
plan are in [.claude/](.claude/PROJECT.md).

## Quick start

Requires [uv](https://docs.astral.sh/uv/). uv installs Python 3.12 if it is missing.

```powershell
uv sync
Copy-Item .env.example .env
```

Replace `JWT_SECRET_KEY` in `.env` with a random value. The app refuses to start without
one of at least 32 characters. To generate one:

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Then create the database and the single local user (the password is prompted, 12+
characters), and start the API:

```powershell
uv run alembic upgrade head
uv run python -m app.cli create-user --username <name>
uv run uvicorn app.main:create_app --factory --reload --host 127.0.0.1
```

- Health: <http://127.0.0.1:8000/api/v1/health>
- Swagger UI: <http://127.0.0.1:8000/docs> (schema at `/openapi.json`). Log in with
  `POST /api/v1/auth/login`, then paste the `access_token` into "Authorize".

Run commands from the repo root: the default database is `./data/career.db`, relative to the
working directory. It holds personal data and is git-ignored. Copy it before applying
migrations to real data.

Locally the API binds to `127.0.0.1` only. The hosted setup below is the reviewed way to
expose it ([task 022](.claude/tasks/022-hosted-neon-render.md)).

## Scheduled jobs and backups

Recurring work runs as CLI jobs, each safe to rerun (`uv run python -m app.cli --help`):
`send-reminders`, `collect-jobs`, `telegram-deliver`, `telegram-poll`, `github-sync`,
`backup`. Register them in Windows Task Scheduler (run it yourself; add `-Telegram` /
`-GitHub` once those are configured in `.env`, `-Unregister` to remove them):

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register-scheduled-tasks.ps1
```

`backup` writes a verified copy to `data/backups/career-<UTC time>.db` and keeps the newest
`BACKUP_KEEP` (8). To restore: stop the API, copy a backup over `data/career.db`, start the
API. See [.claude/tasks/020-hardening.md](.claude/tasks/020-hardening.md) and
[.claude/security-review.md](.claude/security-review.md).

## Hosting (Render + Neon)

The API runs on Render's free web service (Docker), the database is Neon's free Postgres, and
GitHub Actions starts the scheduled jobs by calling the API. Design and tradeoffs:
[.claude/tasks/022-hosted-neon-render.md](.claude/tasks/022-hosted-neon-render.md).

1. **Neon.** Create a project (region: Asia Pacific, Singapore) and copy its connection
   string (`postgresql://...?sslmode=require`).
2. **Move the data.** Bring the local database up to date, then copy it; the command asks
   for the Neon URL (hidden input), migrates Neon, copies every table and checks the counts.
   Neon must be empty.

   ```powershell
   uv run alembic upgrade head
   ```

   ```powershell
   uv run python -m app.cli copy-database
   ```

3. **Render.** New > Blueprint, pick this repository ([render.yaml](render.yaml)). Enter the
   secrets it asks for: `DATABASE_URL` (Neon), a new random `JWT_SECRET_KEY`,
   `JOB_TRIGGER_TOKEN` (random, 32+ characters), `CORS_ALLOWED_ORIGINS` (your frontend's
   origin), `GROQ_API_KEY`. Telegram and GitHub sync variables are added in the dashboard
   when used (`GITHUB_SYNC_TOKEN` instead of Credential Manager).
4. **GitHub Actions.** In this repository's settings add the secrets `API_BASE_URL` (the
   Render URL) and `JOB_TRIGGER_TOKEN` (same value), and the variables
   `TELEGRAM_ENABLED` / `SYNC_GITHUB_ENABLED` set to `true` if used. The schedule is in
   [.github/workflows/scheduled-jobs.yml](.github/workflows/scheduled-jobs.yml); scheduled
   workflows only run from the default branch. "Run workflow" starts one job by hand.
5. **Stop the local schedule**, or reminders and Telegram run twice:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\register-scheduled-tasks.ps1 -Unregister
   ```

Hosted behaviour to expect: the free instance sleeps after 15 idle minutes and the next
request takes about a minute; Telegram commands are handled hourly; LLM calls use Groq only
(Ollama is on your PC); `/docs` is off.

**Backing up Neon** to a local SQLite file (the `backup` job only handles SQLite): point
`DATABASE_URL` at Neon for one command and give a new file as the target, e.g.
`sqlite:///./data/backups/neon-20261218.db`.

```powershell
$env:DATABASE_URL = Read-Host "Neon URL"; uv run python -m app.cli copy-database; Remove-Item Env:DATABASE_URL
```

## Conventions

Every response uses one envelope:

```json
{"success": true, "data": {}, "message": "OK", "meta": {}}
{"success": false, "error": {"code": "VALIDATION_ERROR", "message": "Invalid request.", "details": []}}
```

Every response carries an `X-Request-ID` header, which matches the `request_id` field of the
JSON log lines for that request.

## Development

```powershell
uv run pytest -q
uv run ruff check .
uv run ruff format --check .
uv run alembic check
```

New migration (sequential ids): `uv run alembic revision --autogenerate -m "add jobs" --rev-id 0003`.

## Naukri helper (task 030)

Applies one approved headline or key-skills update. It types the headline and **never clicks
anything on Naukri**: you open the editor, check the text and click Save. Run it by hand on
your own Windows PC (Firefox; install it once with
`uv run --group helper playwright install firefox`).

```powershell
uv run --group helper python -m helper --api-url https://your-api.onrender.com --username <name>
```

1. Approve a suggestion in the dashboard.
2. Run the command and type your API password.
3. First time only: sign in to Naukri in the window that opens.
4. Click the pencil next to "Resume headline"; the text is typed for you. For key skills, or
   if the field is not found, the helper prints the text for you to enter.
5. Click Save on Naukri, then type `saved`. The helper reloads, checks and reports.

The Firefox profile (your Naukri cookies) and screenshots stay in
`%LOCALAPPDATA%\career-naukri-helper`. The headline field selectors have not been tried
against the live site. The check is weak for key skills: a skill elsewhere on the page counts.

