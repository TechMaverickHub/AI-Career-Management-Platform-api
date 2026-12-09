# AI Career Management Platform API

FastAPI backend for a personal, local AI career management platform. It is a single-user
modular monolith that runs on one Windows machine. Project context, architecture and the task
plan are in [.claude/](.claude/PROJECT.md).

## Quick start

Requires [uv](https://docs.astral.sh/uv/). uv installs Python 3.12 if it is missing.

```powershell
uv sync
Copy-Item .env.example .env
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --host 127.0.0.1
```

- Health: <http://127.0.0.1:8000/api/v1/health>
- Swagger UI: <http://127.0.0.1:8000/docs> (schema at `/openapi.json`)

Run commands from the repo root: the default database is `./data/career.db`, relative to the
working directory. It holds personal data and is git-ignored. Copy it before applying
migrations to real data.

The API binds to `127.0.0.1` only. Exposing it on a network needs a separately reviewed
security design.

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

New migration (sequential ids): `uv run alembic revision --autogenerate -m "add users" --rev-id 0002`.
