# 001 — Project setup

Status: 📝 Plan written, awaiting approval. Phase P0. Branch `task/001-project-setup` off `dev`.

## Goal

A runnable FastAPI application with configuration, logging, the response and error envelopes,
a public health endpoint and a working test and lint harness. No database yet (task 002), no
auth (task 003).

## Scope

In:
- `pyproject.toml` managed by uv, Python 3.12, dependencies pinned through `uv.lock`.
- `app/main.py` app factory, `app/api/router.py` mounting `/api/v1`.
- `app/core/config.py` (pydantic-settings), `app/core/exceptions.py` (`AppError`, envelopes,
  handlers), `app/core/logging.py` (JSON formatter, redaction, request id middleware).
- Success envelope helper and common schemas (`app/schemas/common.py`: envelope, pagination
  meta).
- `GET /api/v1/health` (public), returning the envelope with `{status: "ok"}`.
- CORS for `CORS_ALLOWED_ORIGINS`.
- `tests/conftest.py`, tests for the envelope, error handlers and health.
- `.env.example`, `.gitignore` (`.env`, `data/`, `logs/`), `README.md` quick start,
  ruff configuration.

Out: database, Alembic, authentication, any domain endpoint, agents, integrations.

## Assumptions

- The repo root is the backend root; the spec's `backend/` folder is this repo.
- Python 3.12 and uv are installed on the Windows dev machine.
- The health check reports the database in task 002; here it reports the app only.
- `/docs` and `/openapi.json` stay enabled (local, bound to `127.0.0.1`).

## Architecture decisions

- **Envelope in one place.** `success_response(data, message, meta)` builds the success body;
  exception handlers build the error body. Routes return Pydantic response models
  (`Envelope[T]`) so OpenAPI documents the real shape.
- **Error mapping.** `AppError(code, message, status_code, details)` with subclasses added as
  needed. Handlers convert `AppError`, `RequestValidationError` (→ 422 `VALIDATION_ERROR`
  with `{field, message}` details), `HTTPException` (404/405) and unhandled exceptions
  (→ 500 `INTERNAL_ERROR`, logged with request id, no detail leaked).
- **Config.** One `Settings` class: `ENVIRONMENT`, `HOST` (default `127.0.0.1`),
  `DATABASE_URL`, `JWT_SECRET_KEY`, `JWT_EXPIRES_MINUTES`, `CORS_ALLOWED_ORIGINS`,
  `LOG_LEVEL`. Secrets are required in non-test environments; no defaults for secrets.
- **Logging.** One JSON line per request (method, path, status, duration_ms, request_id).
  A redaction filter masks `password`, `token`, `authorization` and similar keys.
- **No premature layers.** `repositories/`, `services/`, `models/` appear in the tasks that
  need them.

## Files to create

- `pyproject.toml`, `uv.lock`, `.env.example`, `.gitignore`, `README.md`
- `app/__init__.py`, `app/main.py`
- `app/core/{config,exceptions,logging}.py`
- `app/api/{__init__,router}.py`, `app/api/v1/{__init__,health}.py`
- `app/schemas/{__init__,common}.py`
- `tests/conftest.py`, `tests/core/test_exceptions.py`, `tests/api/test_health.py`

Dependencies and why: `fastapi` and `uvicorn[standard]` (server), `pydantic-settings`
(config), `httpx` (test client and later integrations); dev: `pytest`, `ruff`. SQLAlchemy,
Alembic, `PyJWT` and `pwdlib` arrive with tasks 002 and 003.

## Implementation plan

1. `uv init`, set Python 3.12, add dependencies, configure ruff and pytest in `pyproject.toml`.
2. Write `Settings` and `.env.example`; a test proves a missing required secret fails fast.
3. Write the envelope schemas and `success_response`.
4. Write `AppError`, handlers and the request id and logging middleware; tests per handler
   (validation error, 404, 405, unhandled exception returns no internals).
5. Add the health router and mount it under `/api/v1`; test the envelope and public access.
6. Add CORS; test an allowed and a disallowed origin.
7. Write the README quick start; confirm `/docs` shows the health endpoint.
8. Run `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest -q`.
9. Update [api-spec.md](../api-spec.md) status, [tasks.md](../tasks.md) and this task's
   handover.

## Edge cases and security

- Unknown routes and wrong methods must also use the error envelope.
- A validation error must not echo the submitted value for sensitive fields.
- Unhandled exceptions return a generic message; the traceback goes only to the log.
- The server binds `127.0.0.1` by default; the README states that exposing it needs a
  reviewed security design.
- `.env` is git-ignored; only `.env.example` with dummy values is committed.

## Risks

| Risk | Mitigation |
|---|---|
| Python 3.12 incompatibility with a later dependency (LangGraph, Playwright) | Pin in `uv.lock`; verify when adding them in tasks 014 and 019 |
| Envelope shape drifts between routes | One helper and a response model; a test asserts the shape |
| Over-building the skeleton | Only the files listed; modules arrive with their tasks |

## Future improvements

- Request rate limiting (task 003, login).
- The health check reports the database (task 002) and providers (task 013).
- A pre-commit hook for ruff, if wanted.

## Checklist

- [x] Plan approved
- [x] `uv sync` works (venv created from `uv.lock`, Python 3.12.12)
- [x] `uv run uvicorn app.main:app --host 127.0.0.1` starts
- [x] `GET /api/v1/health` returns the success envelope
- [x] Validation, 404, 405 and 500 return the error envelope
- [x] Logs are JSON with a request id and no secrets
- [x] `/docs` documents the health endpoint
- [x] ruff and pytest pass
- [x] api-spec, tasks.md and this doc updated

## Deviations from the plan

- **Settings trimmed to what is used:** `LOG_LEVEL` and `CORS_ALLOWED_ORIGINS` only.
  `DATABASE_URL` arrives with task 002 and `JWT_SECRET_KEY` / `JWT_EXPIRES_MINUTES` with task
  003, together with the fail-fast test for a missing secret. `HOST` was dropped: the bind
  address is a uvicorn flag (`--host 127.0.0.1`, also uvicorn's default), not app config.
- **No pagination meta schema yet.** It arrives with the first list endpoint (task 004).
- **`.gitignore` unchanged.** `*.log` and `.env` were already ignored; `data/` is added in
  task 002 with the database file.
- **Added `X-Request-ID`** on every response, matching the log line's `request_id`, so a
  client error report can be traced to the log.
- **Added `tests/core/test_logging.py`** for redaction and the access log.
- Branches: `dev` was created locally from `main`, then `task/001-project-setup` from `dev`.

## Handover

### Summary

A runnable FastAPI app (`app.main:app`, factory `create_app`) with settings, JSON logging
with redaction, one access-log line per request, the success and error envelopes, centralised
exception handlers, CORS, and a public `GET /api/v1/health`.

### Architecture Notes

- `app/schemas/common.py`: `Envelope[T]`, `ErrorEnvelope`, `success_response()`. Routes
  annotate `-> Envelope[Model]`, so OpenAPI shows the real shape.
- `app/core/exceptions.py`: `AppError(code, message, status_code, details, headers)` is what
  services raise. Handlers map `RequestValidationError` → 422 `VALIDATION_ERROR` (field path
  and message only, never the input), Starlette `HTTPException` → fixed codes and messages
  (401/403/404/405, keeping headers such as `Allow`), anything else → 500 `INTERNAL_ERROR`
  with a generic message, logged with the traceback and request id.
- `app/core/logging.py`: `RequestContextMiddleware` is pure ASGI, not `BaseHTTPMiddleware`,
  so an unhandled exception still passes through it and is logged as status 500. The request
  id is stored in `scope["state"]` because the 500 handler runs outside the middleware.
  `JsonFormatter` redacts any `extra=` key containing password, token, secret,
  authorization, api_key or cookie, at any depth. Uvicorn's access log is disabled because
  ours replaces it.
- Starlette limitation: responses built by the 500 handler run outside `CORSMiddleware`, so
  they carry no CORS headers. A browser client sees a 500 as a network error. That is
  acceptable locally; revisit if the frontend needs the body.

### Database Changes

None.

### API Changes

- `GET /api/v1/health` (public) → `{"success": true, "data": {"status": "ok"}, "message": "OK", "meta": {}}`.
- Every response carries `X-Request-ID`.

### Frontend Changes

Base URL, the envelopes and `X-Request-ID` are now real. CORS allows
`http://localhost:5173` by default (`CORS_ALLOWED_ORIGINS`).

### Test Results

`uv run pytest -q`: 12 passed. `uv run ruff check .` and `uv run ruff format --check .`: clean.
Live check: uvicorn on 127.0.0.1 served `/api/v1/health` (200 envelope), `/docs` (200) and an
unknown path (404 envelope), each with one JSON log line.

Files: `pyproject.toml`, `uv.lock`, `.python-version`, `.env.example`, `README.md`,
`app/main.py`, `app/core/{config,exceptions,logging}.py`, `app/api/router.py`,
`app/api/v1/health.py`, `app/schemas/common.py`, package `__init__.py` files,
`tests/conftest.py`, `tests/api/test_health.py`, `tests/core/{test_exceptions,test_logging}.py`.

### Future Work

- Starlette warns that its `TestClient` on `httpx` is deprecated in favour of `httpx2`.
  Switch when the FastAPI test client documents it.
- `httpx` logs each outgoing request at INFO. When integrations land, check that no URL
  carries personal data, or lower that logger to WARNING.
- Login rate limiting (task 003); database and provider status in health (tasks 002 and 013).
