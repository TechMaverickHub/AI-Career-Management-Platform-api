# 002 — Database: SQLAlchemy, SQLite and Alembic

Status: 📝 Plan written, awaiting approval. Phase P0. Branch `task/002-database-alembic`.

## Goal

A SQLite database wired into the app the way every later task will use it: one engine per
app with the right pragmas, a request-scoped session dependency, a declarative `Base` with
constraint naming and a UTC datetime type, Alembic migrations that run on an empty database,
and a health check that reports the database.

No domain tables yet: `users` arrives in task 003 as the first real migration.

## Scope

In:
- Dependencies `sqlalchemy` (2.x) and `alembic`.
- Setting `DATABASE_URL` (default `sqlite:///./data/career.db`).
- `app/core/database.py`: engine factory with SQLite pragmas, session factory, `get_db`
  dependency, `check_database()`.
- `app/models/base.py`: `Base` with a constraint naming convention, `UTCDateTime` column type.
- Alembic: `alembic.ini`, `migrations/env.py`, `script.py.mako`, baseline revision `0001`.
- Health: `data.database: ok | unreachable`; 503 when unreachable.
- `.gitignore`: `data/`.
- Test fixtures: a migrated temporary SQLite file per test, an app bound to it.

Out: any domain table, auth, repositories, services (tasks 003+). Backups (task 020).

## Assumptions

- Commands run from the repo root, so the relative `./data/career.db` resolves there.
- Sync SQLAlchemy is enough: one local user, SQLite serialises writes anyway, and FastAPI
  runs sync routes in its threadpool.
- The schema is created **only** by `alembic upgrade head`, never by `Base.metadata.create_all`
  in app code. The app does not migrate on startup.

## Architecture decisions

- **Engine per app, not a module global.** `create_app(settings)` builds the engine and
  session factory and stores them on `app.state`; `get_db` reads them from the request. Tests
  get an isolated database by passing different settings, with no monkeypatching.
- **Connection pragmas** via a SQLAlchemy `connect` event: `foreign_keys=ON` (SQLite ignores
  foreign keys otherwise), `journal_mode=WAL` (readers do not block the writer, which matters
  once the scheduler and API share the file), `busy_timeout=5000` (wait instead of failing
  with "database is locked").
- `check_same_thread=False`: FastAPI may open and use a session on different threadpool
  threads; each session is still used by one request at a time.
- **Session lifetime:** `get_db` yields a `Session` (`expire_on_commit=False`) and closes it.
  Services commit; closing without commit rolls back. Repositories never commit.
- **Parent directory** of a file database is created when the engine is built, so a fresh
  clone works without a manual `mkdir`.
- **`UTCDateTime` (TypeDecorator over `DateTime`):** rejects naive datetimes on write,
  converts aware values to UTC, and re-attaches `UTC` on read. SQLite stores no offset, so
  without it values come back naive and comparisons with aware datetimes raise `TypeError`.
- **Naming convention** on `Base.metadata` (`pk_`, `fk_`, `uq_`, `ix_`, `ck_`): Alembic batch
  mode on SQLite can only drop or alter constraints that have names.
- **Alembic:** `env.py` reads `DATABASE_URL` from `Settings` (one source of truth, no URL in
  `alembic.ini`), uses `render_as_batch=True` (SQLite cannot `ALTER` most things, so batch
  mode copies the table) and `compare_type=True`. It imports `app.models` so autogenerate and
  `alembic check` see every model. Revision ids are sequential (`0001`, `0002`, ...) set with
  `--rev-id`, matching the task numbering style.
- **Baseline revision `0001_baseline`** is empty: it proves the pipeline on an empty database
  and gives task 003 a parent to build on.
- **Health:** `GET /health` runs `SELECT 1`.
  - OK → 200 `data: {status: "ok", database: "ok"}`.
  - Failure → **503** with the error envelope, code `DATABASE_UNAVAILABLE` and details
    `[{field: "database", message: "unreachable"}]`. The cause is logged, not returned.
  - Trade-off: a 503 lets monitors and the Windows helper detect the problem from the status
    code alone. The alternative, a 200 with `status: "degraded"`, hides it. `dashboard/health`
    (task 005) gives the detailed view, migrations included.
- `check_database(session)` lives in `app/core/database.py`, so the route still holds no
  database code. A `health_service` for one query would be ceremony.

## Files to create or modify

Create:
- `app/core/database.py`
- `app/models/__init__.py` (imports every model module; empty list for now), `app/models/base.py`
- `alembic.ini`, `migrations/env.py`, `migrations/script.py.mako`,
  `migrations/versions/0001_baseline.py`
- `tests/core/test_database.py`, `tests/migrations/test_migrations.py`

Modify:
- `pyproject.toml`, `uv.lock` (dependencies)
- `app/core/config.py` (`database_url`), `.env.example`
- `app/main.py` (build the engine and session factory; dispose the engine on shutdown via lifespan)
- `app/api/v1/health.py` (database status, 503 response documented in OpenAPI)
- `app/core/exceptions.py` (nothing new expected; `AppError` covers the 503)
- `tests/conftest.py` (temporary database fixture), `tests/api/test_health.py`
- `.gitignore` (`data/`), `README.md` (migrate step)
- `.claude/api-spec.md` (health shape, `DATABASE_UNAVAILABLE`), `.claude/database.md`
  (status line), `.claude/tasks.md`, this file

Dependencies and why: `sqlalchemy` (ORM, the specified data layer), `alembic` (the specified
migration tool). Nothing else.

## Implementation plan

0. Branching: `dev` does not have task 001 yet. Fast-forward `dev` to
   `task/001-project-setup` (local only), then cut `task/002-database-alembic` from `dev`.
1. `uv add sqlalchemy alembic`.
2. Add `database_url` to `Settings` and `.env.example`; add `data/` to `.gitignore`.
3. Write `app/models/base.py`: `Base`, naming convention, `UTCDateTime`. Unit tests:
   aware → stored and read back as the same UTC instant; naive → `ValueError`; non-UTC
   offset → converted.
4. Write `app/core/database.py`: `create_db_engine(url)` (pragmas, parent directory),
   `create_session_factory(engine)`, `get_db`, `check_database`. Tests: pragmas are on for a
   new connection (`foreign_keys = 1`, `journal_mode = wal`, `busy_timeout = 5000`).
5. Wire into `create_app` with a lifespan that disposes the engine.
6. `alembic init`-equivalent by hand: `alembic.ini`, `env.py`, template; generate
   `0001_baseline` with `--rev-id 0001`.
7. Migration tests: `upgrade head` on an empty file creates `alembic_version`;
   `downgrade base` works; `alembic check` reports no differences between models and the
   migrated schema.
8. Test fixtures: `database_url` in `tmp_path`, migrated with Alembic's command API; the
   `app` and `client` fixtures use it.
9. Health: database ok → 200; unreachable (URL pointing at a directory, which SQLite cannot
   open) → 503 envelope, no internals in the body.
10. `uv run alembic upgrade head` against the real default URL and start uvicorn; check
    `/api/v1/health` live.
11. ruff, pytest; update docs and the handover.

## Edge cases and security

- `data/` and `*.db` stay out of git: the database will hold personal career data.
- A database error in health must not leak the file path or the SQLite message.
- Relative URL resolved from another working directory creates a second, empty database.
  The README says to run from the repo root; task 020 can make the path absolute.
- `foreign_keys=ON` must be set per connection (SQLite does not persist it); tested on a
  fresh connection, not a reused one.
- Alembic `downgrade` of a batch migration on real data needs a backup first (task 020
  automates backups; until then the README says to copy the file).

## Risks

| Risk | Mitigation |
|---|---|
| "database is locked" once the scheduler writes alongside the API | WAL plus `busy_timeout`; short transactions in services |
| Naive datetimes slipping in | `UTCDateTime` rejects them on write; used for every timestamp column |
| Autogenerate misses a model | `app/models/__init__.py` imports all models; `alembic check` runs in tests |
| SQLite `ALTER` limits break a later migration | Batch mode and named constraints from the first revision |

## Future improvements

- Absolute default database path under a per-user data directory (task 020).
- Backup before migrate (task 020).
- `dashboard/health` reports the current vs head revision (task 005).

## Checklist

- [x] Plan approved
- [x] `dev` fast-forwarded to task 001; branch `task/002-database-alembic` created
- [x] `sqlalchemy` (2.1.10) and `alembic` (1.20.1) added and locked
- [x] `DATABASE_URL` setting, `.env.example`, `data/` ignored
- [x] `Base`, naming convention, `UTCDateTime` with tests
- [x] Engine with pragmas, session dependency, `check_database`, with tests
- [x] Alembic configured; `0001_baseline`; upgrade, downgrade and check tested
- [x] Health reports the database; 503 envelope when unreachable
- [x] Live: `uv run alembic upgrade head` and `/api/v1/health` on the default database
- [x] ruff and pytest pass
- [x] api-spec, database.md, tasks.md, README and this doc updated

## Deviations from the plan

- **Migrations run with foreign keys off, then verified.** Found while writing `env.py`: a
  SQLite batch migration drops and recreates a table, and with `foreign_keys=ON` dropping a
  parent cascade-deletes child rows. `create_db_engine` takes `enforce_foreign_keys`;
  `env.py` passes `False` and runs `PRAGMA foreign_key_check` before the migration commits,
  failing on any violation. The app's engine still enforces foreign keys.
- **Alembic logs through the app's JSON logging**, not an `alembic.ini` logging section. An
  ini `fileConfig` would replace the root handlers and disable existing loggers.
- **`.gitignore` also ignores `*.db`, `*.db-wal` and `*.db-shm`**, in case a database is
  created outside `data/`.
- **Not tested yet:** that `Mapped[datetime]` picks up `UTCDateTime` through
  `type_annotation_map`. It needs a mapped model; task 003's `users` table will test it.
- Importing `app.main` builds the default engine, which creates `./data/` (empty until
  migrated). This is harmless and the folder is ignored.

## Handover

### Summary

SQLite is wired in. Each app instance owns an engine whose every connection turns on foreign
keys, WAL and a 5 s busy timeout, plus a session factory. `DbSession` gives each request a
session. Alembic is configured, with an empty baseline `0001`. `GET /api/v1/health` checks
the database and returns 503 `DATABASE_UNAVAILABLE` when it cannot be reached.

### Architecture Notes

- `app/core/database.py`: `create_db_engine(url, enforce_foreign_keys=True)` (pragmas via a
  `connect` event, parent directory created), `create_session_factory`
  (`expire_on_commit=False`), `get_db` / `DbSession` (closing without commit rolls back),
  `check_database` (raises `DatabaseUnavailableError`, logs the cause).
- `app/models/base.py`: `Base` with the constraint naming convention and
  `type_annotation_map = {datetime: UTCDateTime()}`. `UTCDateTime` stores naive UTC and
  returns aware UTC; it rejects naive input.
- `create_app` stores `engine` and `session_factory` on `app.state`; the lifespan disposes
  the engine on shutdown.
- `migrations/env.py`: URL from `config.attributes["database_url"]` (tests) or
  `Settings.database_url`; `render_as_batch=True`, `compare_type=True`; imports `app.models`
  so autogenerate sees every model; offline mode supported.
- Test fixtures build each test database with `alembic upgrade head`, the same path as the
  real database. `metadata.create_all` is used only for a throwaway table in the type tests.

### Database Changes

Revision `0001_baseline` (empty). No tables.

### API Changes

`GET /api/v1/health`: `data` adds `database: "ok"`; 503 with `DATABASE_UNAVAILABLE` when the
database is unreachable. New error code in [api-spec.md](../api-spec.md).

### Frontend Changes

Health can now return 503 with the error envelope. Treat it as "backend running, database
down".

### Test Results

`uv run pytest -q`: 20 passed (8 new: pragmas on app and migration engines, parent directory,
UTC round trip, naive rejection, upgrade/downgrade on an empty file, `alembic check`, health
503). ruff check and format: clean. Live: `uv run alembic upgrade head` → `0001 (head)`,
`uv run alembic check` → no changes, uvicorn health →
`{"success":true,"data":{"status":"ok","database":"ok"},...}`.

Files: `pyproject.toml`, `uv.lock`, `.gitignore`, `.env.example`, `README.md`, `alembic.ini`,
`migrations/{env.py,script.py.mako,versions/0001_baseline.py}`, `app/core/config.py`,
`app/core/database.py`, `app/models/{__init__,base}.py`, `app/main.py`,
`app/api/v1/health.py`, `tests/conftest.py`, `tests/api/test_health.py`,
`tests/core/test_database.py`, `tests/migrations/{__init__,test_migrations}.py`.

### Future Work

- Test the `type_annotation_map` mapping with the first model (task 003).
- An absolute default database path, and a backup before migrating (task 020).
- `dashboard/health` reports the current revision against head (task 005).
- Generated revisions import `sa` and `op` even when empty; ruff flags that in an empty
  revision, so remove the unused imports there.
