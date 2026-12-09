# 010a — Learning activities

Status: ✅ Done. Phase P1. Branch `task/010a-learning` off `dev`.

Task 010 bundled three unrelated features (learning, interviews, notifications). The project
rule is one feature per task, so it is split into 010a (this), 010b interviews and 010c
notifications (see tasks.md and plan.md).

## Goal

Track learning activities (courses, books, projects, practice), optionally tied to a skill,
with status and hours spent.

## Scope

In:
- Model `learning_activities`, migration `0009`.
- `GET/POST /learning/activities`, `PATCH /learning/activities/{id}`.
- Audit events; a `learning` section in the dashboard overview.

Out:
- `GET /learning/roadmap` moves to task 015, next to `POST /learning/roadmap/generate`. A
  "current roadmap" is the generated one; serving a derived view now and a stored one later
  would change the contract under the frontend.
- Turning a completed activity into skill evidence automatically: verifying a skill stays an
  explicit user action (`POST /skills/{id}/verify`).

## Assumptions

- An activity is something the user plans or does to learn: free-text title, optional skill.

## Architecture decisions

- **Columns:**
  - `id`, `skill_id` FK, nullable, `ON DELETE SET NULL`. An activity outlives a deleted skill;
    skills can't be deleted today, but the rule should be right.
  - `activity` (title ≤ 200)
  - `status` CHECK `planned|in_progress|completed|dropped` (default `planned`)
  - `hours_spent` REAL ≥ 0, ≤ 10,000, at most one decimal (the profile's experience
    validator is reused)
  - `evidence` (≤ 2,000: a certificate link or what was built)
  - `completed_at`, `created_at`, `updated_at`
- **Status is free to move:** learning is not a pipeline; a dropped course can be resumed.
  - `completed_at` is set to now on entering `completed`, unless the request gives one, and is
    cleared on leaving it.
  - `completed_at` without status `completed` is a 422, so the two stay consistent.
  - `completed_at` must not be in the future (5-minute clock skew, as for recruiters).
- **PATCH "update progress":** partial; `activity`, `status`, `hours_spent`, `evidence`,
  `skill_id`, `completed_at`. `hours_spent` is the new total, not an increment, so a retried
  request can't double-count.
- **`skill_id`:** an unknown skill → 404 `NOT_FOUND` ("Skill not found."), as an unknown
  `job_id` does for applications.
- **List:**
  - Filters: `status`, `skill_id`.
  - `sort`: `updated_at`, `activity`, `hours_spent`, `completed_at`, with `-` for
    descending; default `-updated_at`. Nulls last; paginated.
  - Items include `skill {id, name, verification_status}` or null.
- **Audit:**
  - `learning.activity_added`
  - `learning.activity_updated` (`{fields}`)
  - `learning.status_changed` (`{from, to}`)

  These follow the applications convention. Titles and evidence text are user text and are
  not recorded.
- **Dashboard:** `learning {by_status, hours_total}`.

## Files to create or modify

Create: `app/models/learning.py`, `app/repositories/learning_repository.py`,
`app/services/learning_service.py`, `app/schemas/learning.py`, `app/api/v1/learning.py`,
`migrations/versions/0009_learning_activities.py`, `tests/api/test_learning.py`.

Modify: `app/models/__init__.py`, `app/api/router.py`,
`app/{schemas/dashboard,services/dashboard_service}.py`, `app/services/skill_service.py` (if
the skill lookup needs exposing), `.claude/{api-spec,database,tasks,plan}.md`.

## Implementation plan

1. Model, migration 0009, `alembic check`.
2. Repository; service; schemas; router; dashboard section.
3. Tests:
   - auth on every route
   - create with and without a skill; unknown skill → 404
   - `completed_at` rules (set, given, cleared, future, without completed)
   - hours validation; partial PATCH; status moves audited
   - list filters, sorts, pagination
   - dashboard totals
   - `ON DELETE SET NULL`
4. ruff, pytest, a live check; docs and handover.

## Edge cases and security

- `hours_spent: 0.15` → 422 (one decimal); `-1` → 422; `null` → 422 (it defaults to 0
  and stays a number).
- Moving from `completed` to `completed` with a new `completed_at` updates the date.

## Risks

| Risk | Mitigation |
|---|---|
| Free status moves hide mistakes | Every status change is audited with from/to |

## Future improvements

- The roadmap (015); suggesting skill evidence from completed activities (with approval).

## Checklist

- [x] Model, migration 0009, `alembic check`
- [x] Repository, service, schemas, routes, dashboard
- [x] Tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- **A database CHECK backs the completion rule:**
  `(status = 'completed') = (completed_at IS NOT NULL)`, alongside the service logic, so no
  write path can break it. Another CHECK keeps `hours_spent ≥ 0`.
- **`one_decimal_place`** (was `_one_decimal_place` in `schemas/career_profile.py`) is now
  public, because learning reuses it. It is a rename only.
- **Re-sending `completed` keeps the original `completed_at`**; only an explicit
  `completed_at` changes it. Otherwise a retried request would move the completion date.
- **Docs:** `tasks.md` and `plan.md` show the 010 split. Row 015 carries the roadmap
  endpoints, and api-spec marks `GET learning/roadmap` as 015.

## Handover

### Summary

Learning activities can be added (optionally for a skill), listed with filters and sorts, and
updated with progress: status, total hours, evidence. Completion time always matches the
status. The dashboard shows activities per status and total hours. This is the first third of
the original task 010.

### Architecture Notes

- **`learning_service`:**
  - `update_activity` pops `status` and `completed_at`, applies the other fields, then
    `_apply_status` keeps `completed_at` in step.
  - An unknown `skill_id` is resolved through `skill_service.get_skill` (404) before
    anything changes.
- **Database safety:** the `completed_at` CHECK and `ON DELETE SET NULL` on `skill_id`.
- **List:** filter, sort and count follow the same pattern as the other modules.

### Database Changes

Migration `0009_learning_activities` (see [database.md](../database.md)).

### API Changes

- `GET/POST /api/v1/learning/activities` and `PATCH /api/v1/learning/activities/{id}`.
- `GET /learning/roadmap` moves to 015.
- Dashboard overview gains `learning {by_status, hours_total}`.

### Frontend Changes

- **Progress form:** send `hours_spent` as the new total.
- **Completion:** "Mark complete" sends `status: completed`. To back-date, send `completed_at`
  with an offset.
- **Roadmap view:** none yet.

### Test Results

`uv run pytest -q`: 388 passed (98 s; the test-speed branch isn't merged). ruff and
`alembic check`: clean.

The new tests cover:
- **Create:**
  - auth on every route
  - defaults and a skill link
  - completed at create, now and back-dated
  - 10 invalid creates; a future completion
  - unknown skill → 404, with nothing changed
- **Update:**
  - partial update
  - complete, re-send, correct and reopen (`completed_at` in step)
  - 5 invalid updates; 404
- **Audit and integrity:** events without user text; activities kept with a null skill when
  the skill is deleted.
- **List and dashboard:**
  - 9 list cases (sorts including null `completed_at`, filters)
  - pagination and bad parameters
  - dashboard totals

Live check with uvicorn and a scratch database:
- create for a skill → `planned`, 0 h
- complete with 6.5 h → `completed_at` set
- reopen → cleared
- overview hours 6.5
- `GET /learning/roadmap` → 404 (not built yet, by design)

Files:
- `app/models/{__init__,learning}.py`
- `app/repositories/learning_repository.py`
- `app/services/{learning_service,dashboard_service}.py`
- `app/schemas/{learning,dashboard,career_profile}.py`
- `app/api/v1/learning.py`, `app/api/router.py`
- `migrations/versions/0009_learning_activities.py`
- `tests/api/test_learning.py`
- `.claude/{api-spec,database,tasks,plan}.md`

### Future Work

- **Roadmap:** generated and current, in 015.
- **Skill evidence from learning:** suggest evidence from completed learning, behind
  approval.
- **Test speed:** about 100 s now. Merging the test-speed branch is worth doing before 010b.
