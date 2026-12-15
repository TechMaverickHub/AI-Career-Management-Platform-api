# AI Career Management Platform API

FastAPI backend for a personal, local AI career management platform. It is a single-user
modular monolith that runs on one Windows machine. Project context, architecture and the task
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

The API binds to `127.0.0.1` only. Exposing it on a network needs a separately reviewed
security design.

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
