# 005 — Dashboard and audit log foundation

Status: ✅ Done. Phase P1. Branch `task/005-dashboard-audit` off `dev`.

## Goal

An audit log that records what happened (sanitized, never personal data), and the three
dashboard endpoints the frontend's home screen needs: overview, recent activity and
application health. This completes the first delivery (001–005).

## Scope

In:
- Model `audit_events`, migration `0004`; `audit_repository`, `audit_service.record_event`.
- Events from existing features: `auth.login`, `auth.login_failed`, `auth.logout`,
  `auth.password_changed`, `career_profile.updated`, `career_profile.imported`.
- `GET /dashboard/overview`, `GET /dashboard/activity` (paginated), `GET /dashboard/health`.
- `app/core/migrations.py`: current revision against head.

Out:
- Overview figures for modules that don't exist yet (applications, jobs, recommendations,
  approvals, notifications). Each later task adds its own section to the overview; the
  response only grows.
- `GET/PATCH /settings`: there is no user-editable setting yet (everything is in `.env`).
  These move to task 013, where provider settings become the first editable ones.
- Agent audit (`agent_runs`, `agent_audit_logs`, task 014).

## Assumptions

- The audit log is for the user and for debugging, not for compliance: no tamper-proofing.
- Overview completeness counts six fields the user would fill to be matched well: target
  roles, experience, locations, company types, expected salary and goals. Current salary is
  left out, because many people choose not to record it.

## Architecture decisions

- **`record_event` adds to the caller's transaction and never commits.** The event and the
  change it describes commit together or not at all. The exception is a failed login: there
  is no other change, so the auth service commits the event before raising.
- **Summaries are fixed strings written by code** ("Career profile updated (snapshot v2)."),
  never user input. `metadata` holds only ids, versions and sources: no usernames,
  passwords, salaries or free text. Tests assert this.
- **`GET /dashboard/overview` never creates the profile.** A read-only dashboard must not
  write; a missing profile is 0 % complete.
- **`GET /dashboard/health` is authenticated and detailed:** `database`, `migrations
  {current, head, up_to_date}` and the app `version`. It reports `degraded` (still 200) when
  the database is behind head, because the endpoint's job is to show the state. The public
  `/health` stays minimal. An unreachable database cannot authenticate anyone, so that case
  belongs to `/health`.
- **The migration head is read from the Alembic scripts once per process** (cached) and the
  current revision from the database on each call.
- Activity is newest first and uses the shared pagination. There is no filter yet;
  `event_type` filtering can come when the list grows.

## Files to create or modify

Create: `app/models/audit.py`, `app/repositories/audit_repository.py`,
`app/services/{audit_service,dashboard_service}.py`, `app/schemas/dashboard.py`,
`app/api/v1/dashboard.py`, `app/core/migrations.py`,
`migrations/versions/0004_audit_events.py`, `tests/api/test_dashboard.py`,
`tests/services/test_audit_events.py`.

Modify: `app/models/__init__.py`, `app/services/{auth_service,career_profile_service}.py`,
`app/api/router.py`, `.claude/{api-spec,database,tasks,UI}.md`.

## Implementation plan

1. Model, migration 0004, `alembic check`.
2. Repository and `audit_service` (`record_event`, `list_events`, `last_event_at`,
   `count_since`).
3. Record events in the auth and career profile services.
4. `core/migrations.py`, `dashboard_service` (`completeness`, `overview`, `health`), schemas,
   router.
5. Tests:
   - events are written for each action, carry no secrets, and are rolled back with their
     change
   - activity: pagination and order
   - overview: completeness maths, no profile created, last login, 7-day count
   - health: up to date, and degraded on a database one revision behind
   - every dashboard route needs a token
6. ruff, pytest, a live check; docs and handover.

## Edge cases and security

- The failed-login event records no username (it could be a mistyped password).
- Rate-limited attempts are not recorded: an attacker should not be able to flood the table.
- `entity_id` is an internal UUID only.

## Risks

| Risk | Mitigation |
|---|---|
| The audit table grows without limit | Small rows; retention belongs to the backup and hardening work (task 020) |
| A later module writes personal data into a summary | The convention is in coding-standards; tests cover the existing events |

## Future improvements

- An `event_type` filter on activity; retention (task 020).
- Overview sections for applications, jobs, approvals and notifications (tasks 006–012).

## Checklist

- [x] Model, migration 0004, `alembic check`
- [x] Audit repository and service
- [x] Events in auth and career profile
- [x] Dashboard service, migration status, routes
- [x] Tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- **`app.__version__`** (`app/__init__.py`) is the one place the version lives; `main.py`
  and dashboard health both read it.
- **Profile reads for the dashboard go through `career_profile_service`** (`find_profile`,
  `missing_fields`, `latest_snapshot_version`, `COMPLETENESS_FIELDS`), so completeness rules
  live with the profile, not in the dashboard.
- **Audit convention added to coding-standards.md**, so later modules follow the same rules
  for summaries and metadata.
- `GET/PATCH /settings` moved to task 013 (planned in Scope; recorded in api-spec and
  tasks.md).

## Handover

### Summary

Every login, failed login, logout, password change and profile save now writes an audit
event in the same transaction. The dashboard has three endpoints:
- an overview: profile completeness, latest snapshot, 7-day activity, last login
- activity: a paginated audit feed
- health: database, migrations current against head, and version

The first delivery (001–005) is complete.

### Architecture Notes

- `audit_service.record_event` never commits. Callers commit the event with their change.
  The failed-login path commits the event alone before raising, because no other change
  exists. Rate-limited attempts are not recorded.
- Summaries are fixed sentences; metadata holds only ids, versions and sources. A test
  checks that stored events contain no password, salary, email, phone number or username.
- `dashboard_service` assembles from the owning services (`career_profile_service`,
  `audit_service`) and never writes. A missing profile is 0 % and is not created.
- `app/core/migrations.py`: `head_revision()` is cached per process from `alembic.ini`;
  `current_revision(session)` reads `alembic_version`. Health reports `degraded` (200) when
  they differ.

### Database Changes

Migration `0004_audit_events`: `audit_events` (see [database.md](../database.md)).

### API Changes

- `GET /api/v1/dashboard/overview`, `GET /api/v1/dashboard/activity` and
  `GET /api/v1/dashboard/health`.
- The login, logout, change-password and profile endpoints now also write audit events; their
  responses are unchanged.

### Frontend Changes

- Home screen: overview (completeness with the missing fields to prompt for), activity
  feed (paginated; show `summary` and `created_at`), and a health badge (`status`; show
  "update the database" when `migrations.up_to_date` is false).
- New overview sections will appear in later tasks; the response only grows.

### Test Results

`uv run pytest -q`: 100 passed in about 16 s. ruff and `alembic check`: clean.

The new tests cover:
- auth on every dashboard route
- event order and types across login, failed login, update and import
- the snapshot version in summary and metadata
- no secrets or personal data in stored events
- rate-limited attempts are not recorded
- activity pagination
- the empty overview creates no profile
- completeness maths (4 of 6 → 50 %; current salary ignored) and activity counts
- health up to date, and degraded on a database at `0003`
- `record_event` rolls back with its transaction and is kept on commit

Live check with uvicorn and a scratch database: overview 33 % with 1 snapshot; activity
"Career profile updated (snapshot v1). | Logged in."; health `0004`/`0004`, `ok`.

Files: `app/__init__.py`, `app/main.py`, `app/core/migrations.py`,
`app/models/{__init__,audit}.py`, `app/repositories/audit_repository.py`,
`app/services/{audit_service,dashboard_service,auth_service,career_profile_service}.py`,
`app/schemas/dashboard.py`, `app/api/v1/dashboard.py`, `app/api/router.py`,
`migrations/versions/0004_audit_events.py`, `tests/api/test_dashboard.py`,
`tests/services/{__init__,test_audit_events}.py`,
`.claude/{api-spec,database,coding-standards,tasks}.md`.

### Future Work

- An `event_type` filter on activity, and audit retention (task 020).
- Overview sections for applications, jobs, approvals and notifications (tasks 006–012).
- The test suite is now about 16 s, mostly argon2 logins (see task 004's note on test
  hashing).
