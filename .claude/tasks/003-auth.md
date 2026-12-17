# 003 — Auth: user, JWT login, logout, me, change-password

Status: ✅ Done. Phase P0. Branch `task/003-auth` off `dev`.

## Goal

Single-user authentication: a local user created from the command line, JWT bearer login,
logout that really revokes the token, `me`, password change, and one `CurrentUser`
dependency that every later router uses.

## Scope

In:
- Dependencies `PyJWT` (tokens) and `pwdlib[argon2]` (argon2id hashing).
- Settings `JWT_SECRET_KEY` (required, ≥ 32 characters) and `JWT_EXPIRES_MINUTES` (60).
- Models `users` and `revoked_tokens`, migration `0002`.
- `app/core/security.py` (hashing, token encode/decode), `app/core/rate_limit.py` (failed
  login limiter), `app/core/dependencies.py` (`CurrentUser`).
- `app/repositories/auth_repository.py`, `app/services/auth_service.py`,
  `app/schemas/auth.py`, `app/api/v1/auth.py`.
- CLI `uv run python -m app.core.cli create-user --username <name>` (password prompted twice).
- Endpoints `POST auth/login`, `POST auth/logout`, `GET auth/me`, `POST auth/change-password`.

Out: multiple users, roles, refresh tokens, password reset by email (no email, single local
user), protection of later routers (each task adds `CurrentUser` to its own router).

## Assumptions

- Exactly one user. The CLI refuses to create a second one; there is no HTTP sign-up.
- The API is local (`127.0.0.1`), so every request comes from the same address; the login
  limiter keys on the username.
- Access tokens only, 60 minutes. The frontend logs in again on 401.

## Architecture decisions

- **Login takes JSON** `{username, password}`, not the OAuth2 form, so the response stays in
  the envelope. Swagger's "Authorize" uses `HTTPBearer`: paste the token.
- **Token claims:** `sub` (user id), `jti` (uuid4), `iat`, `exp`, `ver` (the user's
  `token_version`). HS256, decoded with `algorithms=["HS256"]` and all claims required, so
  `alg: none` and missing claims are rejected.
- **Revocation, two mechanisms:**
  - Logout stores the token's `jti` in `revoked_tokens` until its `exp`. Expired rows are
    purged on each logout.
  - Change-password increments `users.token_version`. Every token carrying the old `ver` is
    rejected at once, on any device, without listing them. That is exact; comparing `iat`
    with a timestamp would leave a one-second window.
- **Same failure for unknown user and wrong password** (401 `INVALID_CREDENTIALS`). Unknown
  users still run one argon2 verification against a fixed dummy hash, so timing does not
  reveal whether the username exists.
- **Failed-login limiter:** 5 failures per username in 5 minutes → 429 `RATE_LIMITED` with
  `Retry-After`. In-memory with a lock, stored on `app.state` (one process; a restart clears
  it, which is fine locally). A success clears the username's failures. Fixed constants, not
  settings: there is no need to tune them.
- **Usernames** are 3–50 characters `[a-z0-9._-]`, stored lower-case; login lower-cases the
  input. Passwords are 12–128 characters. The new password must differ from the current.
- **Wrong current password on change-password** → 422 `VALIDATION_ERROR` on
  `current_password`, not 401: a 401 tells the frontend the session ended, which it has not.
- **`CurrentUser` dependency** (`app/core/dependencies.py`): bearer header → decode →
  revoked? → load user → `ver` matches? Any failure → 401 `NOT_AUTHENTICATED` with
  `WWW-Authenticate: Bearer`, the same message for every cause.
- **Repositories are module functions** taking a `Session`; there is one implementation, so
  no class or protocol. The service owns the commits.
- **Shared model columns:** `uuid_pk` and `TimestampMixin` (`created_at`, `updated_at`, set in
  Python as aware UTC) go into `app/models/base.py`, since every table from task 004 uses them.
- **App startup now needs `JWT_SECRET_KEY`**, so `app/main.py` must not build an app at
  import time (tests and Alembic import it without a `.env`). Uvicorn uses the factory:
  `uv run uvicorn app.main:create_app --factory`. `migrations/env.py` reads settings only when
  no URL is passed in, so tests migrate without a secret.

## Files to create or modify

Create: `app/core/{security,rate_limit,dependencies,cli}.py`, `app/models/auth.py`,
`app/repositories/{__init__,auth_repository}.py`, `app/services/{__init__,auth_service}.py`,
`app/schemas/auth.py`, `app/api/v1/auth.py`, `migrations/versions/0002_auth.py`,
`tests/core/{test_security,test_rate_limit,test_config}.py`, `tests/api/test_auth.py`,
`tests/core/test_cli.py`.

Modify: `pyproject.toml`, `uv.lock`, `app/core/config.py`, `app/core/exceptions.py`,
`app/models/{__init__,base}.py`, `app/main.py`, `app/api/router.py`, `migrations/env.py`,
`tests/conftest.py`, `.env.example`, `README.md`, `.claude/{CLAUDE,api-spec,database,tasks}.md`.

## Implementation plan

1. `uv add pyjwt "pwdlib[argon2]"`.
2. Settings: `jwt_secret_key: SecretStr` (min 32), `jwt_expires_minutes`; test the failure
   without a secret.
3. `security.py`: hash/verify, `create_access_token`, `decode_access_token`; unit tests
   (round trip, expired, tampered, `alg: none`, missing claim).
4. Models and `TimestampMixin`; migration `0002` by autogenerate; `alembic check`.
5. Repository, rate limiter (unit tests with a fake clock), service, dependency, router.
6. CLI `create-user`; tests for creation and the refusal of a second user.
7. Factory start-up, env.py change, conftest fixtures `user` and `auth_headers`.
8. API tests: login, same 401 for unknown user and wrong password, 429 after 5 failures,
   `me` with and without a token, logout revokes, change-password revokes every old token
   and the new password works, 422 for the wrong current password, timestamps come back as
   aware UTC.
9. Live: create a local `.env` with a random secret if missing, migrate, create a user, log
   in through uvicorn.
10. ruff, pytest; docs and handover.

## Edge cases and security

- Passwords, hashes and tokens never appear in logs or responses (redaction covers `extra=`;
  validation errors never echo input).
- `exp` is checked by PyJWT with no leeway; tokens without `exp` are rejected.
- A deleted user's token, or a malformed `sub`, is a 401, not a 500.
- `revoked_tokens` cannot grow without bound: expired rows are purged on logout.
- The CLI reads the password with `getpass` (never a command-line argument, which would end
  up in shell history) and asks twice.

## Risks

| Risk | Mitigation |
|---|---|
| Argon2 makes the test suite slow | Hashing runs only in auth tests and fixtures; measured below |
| The limiter locks out the real user during an attack | Local-only API; the lock lasts at most 5 minutes |
| Secret left at the example value | `.env.example` says to replace it; the README shows how to generate one |

## Future improvements

- Refresh tokens or sliding sessions if 60-minute logins become annoying for the frontend.
- A `reset-password` CLI command for a forgotten password.

## Checklist

- [x] Dependencies (`pyjwt` 2.15.1, `pwdlib[argon2]` 0.4.2), settings, security helpers with tests
- [x] Models, migration 0002, `alembic check`
- [x] Repository, limiter, service, dependency, routes, CLI
- [x] API, CLI and limiter tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- **CLI at `app/cli.py`** (`python -m app.cli`), not `app/core/cli.py`. It composes config,
  database and services; inside `core` it would make the lowest layer import services.
- **Migrations render `UTCDateTime` as `sa.DateTime()`** (`render_item` in `env.py`).
  Autogenerate had written `app.models.base.UTCDateTime()` with no import, and migrations
  should not depend on app code that may change.
- **`error_responses(*codes)` helper** in `app/schemas/common.py` documents error envelopes
  in OpenAPI; health uses it too.
- **Username normalisation uses a `BeforeValidator`.** `StringConstraints(to_lower=True)`
  checks the pattern on the raw value, so `Owner` was rejected.
- **`FieldValidationError`** (one-field 422) and **`RateLimitedError`** were added to
  `app/core/exceptions.py`, next to `NotAuthenticatedError`.
- **The migration test compares against the script head** instead of a hard-coded `0001`,
  so it doesn't need editing on every migration.
- **A local `.env`** was created with a random `JWT_SECRET_KEY` (git-ignored) so Alembic and
  the app run on this machine. The live check used a scratch database, so
  `data/career.db` has the auth tables but no user.

## Handover

### Summary

Single-user authentication. The CLI creates the one user. Login returns a 60-minute JWT,
with a failed-login limiter. Logout revokes that token. `me` returns the user.
Change-password revokes every token. `CurrentUser` is ready for every later router.

### Architecture Notes

- Layers: `app/api/v1/auth.py` → `app/services/auth_service.py` →
  `app/repositories/auth_repository.py` (module functions) → `app/models/auth.py`. The
  security primitives are in `app/core/security.py`; the dependency wiring is in
  `app/core/dependencies.py`.
- `authenticate_token`: decode (signature, `exp`, all claims, HS256 only) → `jti` not
  revoked → user exists → `token_version` matches. Every failure is the same 401.
- The limiter (`FailureRateLimiter`) is generic (`check`, `record_failure`, `reset`), keyed by
  lower-cased username, stored on `app.state`, and tested with a fake clock.
- `app.state` now holds `settings`, `engine`, `session_factory` and `login_limiter`;
  `AppSettings` and `LoginLimiter` dependencies read them.
- `UUIDPk` and `TimestampMixin` in `app/models/base.py` are for every table from task 004 on.
- No module-level app any more: `uvicorn app.main:create_app --factory`.

### Database Changes

Migration `0002_auth`: `users` (`id`, `username` unique + lower-case CHECK,
`password_hash`, `token_version`, timestamps) and `revoked_tokens` (`jti`, `expires_at`
indexed, `revoked_at`).

### API Changes

`POST /api/v1/auth/login`, `POST /api/v1/auth/logout`, `GET /api/v1/auth/me`,
`POST /api/v1/auth/change-password`. Error codes `INVALID_CREDENTIALS`, `NOT_AUTHENTICATED`
and `RATE_LIMITED` are live. Details are in [api-spec.md](../api-spec.md).

### Frontend Changes

- Log in with JSON `{username, password}`, then send `Authorization: Bearer <token>`.
- On any 401 `NOT_AUTHENTICATED`, go to the login screen. Tokens last 60 minutes; there is
  no refresh token.
- After change-password, every token is invalid: send the user to log in again.
- A 422 from change-password keeps the session; show the field error.

### Test Results

`uv run pytest -q`: 52 passed in about 7 s; argon2 makes auth tests about 0.3–0.6 s each.
ruff check and format: clean. `alembic check`: no changes.

The new tests cover:
- tokens: round trip, expired, wrong key, other algorithm, `alg: none`, missing or
  non-integer `ver`
- the limiter: window, retry-after, independent keys, reset
- settings: missing or short secret
- login: success, case-insensitive username, the same 401 for wrong password and unknown
  user, 429 after 5 failures
- `me`: with a token, and missing, garbage or wrong-scheme tokens
- logout: revokes only that token
- change-password: revokes all tokens and the new password works; 422 for a wrong current,
  unchanged or short password
- timestamps come back as aware UTC (this confirms `type_annotation_map`)
- CLI: create, refuse a second user, mismatch, short password, bad username

Live check with uvicorn and a scratch database: create-user → login (3600 s) → me → logout →
me 401. No password or token appeared in the logs.

Files: `pyproject.toml`, `uv.lock`, `.env.example`, `README.md`, `app/cli.py`,
`app/main.py`, `app/core/{config,exceptions,security,rate_limit,dependencies}.py`,
`app/models/{__init__,base,auth}.py`, `app/repositories/{__init__,auth_repository}.py`,
`app/services/{__init__,auth_service}.py`, `app/schemas/{auth,common}.py`,
`app/api/router.py`, `app/api/v1/{auth,health}.py`, `migrations/env.py`,
`migrations/versions/0002_auth.py`, `tests/conftest.py`, `tests/api/{test_auth,test_health}.py`,
`tests/core/{test_security,test_rate_limit,test_config,test_cli}.py`,
`tests/migrations/test_migrations.py`, `.claude/{CLAUDE,api-spec,architecture,database,tasks}.md`.

### Future Work

- A `reset-password` CLI command, for a forgotten password.
- Refresh tokens, if 60-minute sessions are annoying in the frontend.
- The limiter keys on the username, so an attacker on the machine could lock the user out
  for 5 minutes. That is acceptable while the API is local-only; revisit with any network
  exposure.
