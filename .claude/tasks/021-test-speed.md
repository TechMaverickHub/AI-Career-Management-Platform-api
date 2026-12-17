# 021 — Test suite speed

Status: ✅ Done. Test infrastructure only. Branch off `task/007-applications` (the newest
work; 007 is not merged into `dev` yet).

Numbered 021 because 008–020 are already planned in [tasks.md](../tasks.md) and 008
(recruiters) is being built in parallel; 021 is the first number nothing else uses.

## Goal

Make `uv run pytest -q` substantially faster without weakening what the tests check. Task 004
set the trigger ("past about 30 s, use cheaper argon2 parameters in tests"); 006 and 007
recorded 30 s and 42 s.

## Scope

In:
- `tests/conftest.py`: migrate once per session into a template database and copy it per
  test; a cheap argon2id hasher for the test session.
- `tests/core/test_security.py`: the password hashing test keeps production's hasher.

Out:
- Any change under `app/`. Production hashing parameters are unchanged.
- Parallel test runs (`pytest-xdist`): no new packages.

## Assumptions

- Where the time went (measured before the change, `--durations`): every API test's setup
  ran `alembic upgrade head` (0001…0006) on a new file (≈0.5–1 s each), and every login
  or user creation ran argon2id at pwdlib's defaults (64 MiB, t=3).
- A copy of a file migrated by Alembic is the same database as one migrated in place.

## Architecture decisions

- **Template database, one copy per test.** A session fixture `migrated_template` runs the
  real migrations once into a file under pytest's session temp directory. `database_url`
  copies that file into the test's `tmp_path`, so every test still has its own isolated
  database and tests cannot see each other's rows.
  - Alembic's `env.py` disposes its engine when done; closing the last connection
    checkpoints SQLite's WAL into the main file and removes the `-wal` file, so copying the
    `.db` file alone is complete.
  - Tests that exercise migrations on purpose still run them for real on their own files:
    `tests/migrations/test_migrations.py` (upgrade head, downgrade base) and
    `test_health_is_degraded_when_the_database_is_behind` (upgrade to `0003`).
    `test_models_and_migrations_agree` runs `alembic check` against a copy of the template,
    which was built by those same migrations.
- **Cheap hashing in tests only.** There is no hasher dependency in `app/`: the hasher is the
  module-level `app.core.security._password_hash`. Adding a setting or dependency for
  argon2 cost would put test-only configuration into the app, so instead a session-scoped
  autouse fixture in `conftest.py` monkeypatches that object to argon2id at the lowest cost
  argon2 accepts (t=1, m=8 KiB, p=1).
  - Still argon2id through pwdlib, so hash format, verification and the unknown-user timing
    path all run the same code.
  - `test_password_hash_verifies_only_the_same_password` puts the original object
    (`PRODUCTION_PASSWORD_HASH`, captured before patching) back, so production's real hasher
    is still exercised once.
  - `_dummy_hash()` is `@cache`d and in tests is made by the cheap hasher. Argon2
    verification reads its parameters from the hash, so this is consistent either way.

## Files to create or modify

- `tests/conftest.py` — template database, `database_url` copies it, cheap hasher fixture.
- `tests/core/test_security.py` — hashing test uses production's hasher.
- `.claude/tasks.md` — row 021.
- `.claude/tasks/021-test-speed.md` — this document.

## Implementation plan

1. Measure the baseline (`uv run pytest -q --durations=8`).
2. Add `migrated_template` (session) and make `database_url` copy it.
3. Add the session-scoped autouse cheap hasher; keep production's in the hashing test.
4. Run the suite (same count), ruff check and format; record timings.

## Edge cases and security

- Tests that need a database at another revision, or none, build their own (unchanged).
- The patch is in `tests/` only; nothing in `app/` knows tests exist. `PasswordHash`
  parameters in production remain pwdlib's recommended defaults.
- A hash written by the cheap hasher never leaves a test's temporary database.

## Risks

- A future migration test that depends on `database_url` being migrated *in place* (for
  example, inspecting Alembic's output) would now see a copy. Such a test should build its
  own file, as the existing migration tests do.
- A future fixture that reads `security._password_hash` at import time, before the session
  fixture runs, would see production's hasher (slow, still correct).

## Future improvements

- If the suite grows past ~30 s again, the next costs are `create_app` per test and the
  `TestClient` startup; `pytest-xdist` would parallelise but is a new package.

## Checklist

- [x] Baseline measured
- [x] Template database copied per test; migration tests still migrate for real
- [x] Cheap argon2id in tests; production hasher unchanged and still tested once
- [x] `uv run pytest -q`: 261 passed (same count)
- [x] `uv run ruff check .` and `uv run ruff format --check .`: clean
- [x] Timings recorded

## Deviations from the plan

- The brief suggested a hasher "through the existing dependency/settings seams". There is no
  such seam for the hasher (`_password_hash` is a module global), and adding one would put
  test-only configuration into `app/`, so the tests monkeypatch it instead.

## Handover

### Summary

The suite now migrates once per session and copies the migrated file per test, and hashes
passwords with minimum-cost argon2id in tests. Same 261 tests; about 3–4× faster.

### Architecture Notes

See "Architecture decisions". New tests get the speed-up automatically through the existing
`database_url` / `user` / `auth_headers` fixtures. A test that needs production's hasher
monkeypatches `security._password_hash` back to `PRODUCTION_PASSWORD_HASH`.

### Database Changes

None.

### API Changes

None.

### Frontend Changes

None.

### Test Results

Same machine, back-to-back runs of `uv run pytest -q` (the machine is noisy, so ranges):

| | Before | After |
|---|---|---|
| 261 tests | 51.8 s, 60.8 s | 13.5 s, 18.0 s, 18.7 s |

Slowest single test after the change: ≈0.24 s (was ≈1.0 s setup per API test).
`uv run ruff check .` and `uv run ruff format --check .`: clean.

### Future Work

See "Future improvements".
