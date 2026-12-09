# 010b — Interviews

Status: ✅ Done. Phase P1. Branch `task/010b-interviews` off `dev`. The second part of
the original task 010.

## Goal

Record the interviews of each application: round, type, when, and what was learned
(feedback, strengths, weaknesses, next actions).

## Scope

In:
- Model `interviews`, migration `0010`.
- `GET/POST /interviews`, `GET/PATCH /interviews/{id}`.
- The application delete rule that task 007 left open.
- Audit events; an `interviews` section in the dashboard overview.

Out:
- `POST /interviews/{id}/prepare` (preparation material): task 015.
- Changing the application's status automatically when an interview is added. Status moves
  stay explicit (`PATCH /applications/{id}`); the frontend can offer it.
- Interview delete: not in the endpoint inventory.

## Assumptions

- Every interview belongs to an application (the documented FK is not nullable).
- An interview may be recorded before it is scheduled (no date yet) or after it happened.

## Architecture decisions

- **Columns:**
  - `application_id` FK, required, `ON DELETE CASCADE`
  - `round` INT 1–20
  - `interview_type` CHECK
    `phone_screen|technical|system_design|behavioral|hr|managerial|take_home|other`
  - `scheduled_at` (aware datetime, nullable)
  - `feedback` (≤ 5,000)
  - `strengths`, `weaknesses`, `next_actions`: JSON lists of ≤ 20 items, each ≤ 200
    characters, trimmed and de-duplicated by the profile's list normaliser
  - `created_at`, `updated_at`
- **One interview per `(application, round)`:** unique; a clash is 409 `CONFLICT`. Two
  "round 2"s for one application is almost always a typo.
- **Application delete cascades to its interviews.**
  - With RESTRICT, an application with interviews could never be deleted, since there is no
    interview delete endpoint.
  - The delete is explicit and audited. api-spec now says that deleting an application deletes
    its interviews.
- **Unknown `application_id`** → 404 ("Application not found."), as an unknown job does for
  applications. The application can't be changed by PATCH (`extra=forbid`).
- **List:**
  - Filters: `application_id`, `interview_type`, `upcoming=true` (`scheduled_at` ≥ now).
  - `sort`: `scheduled_at` (default, so the soonest comes first), `round`, `updated_at`, with
    `-` for descending. Unscheduled interviews go last.
  - Items include `application {id, role, status, company {…}}`. Paginated.
- **Audit:**
  - `interview.created` (`{interview_type, round}`)
  - `interview.updated` (`{fields}`)

  Feedback and the lists are user text (they may name interviewers) and are never recorded.
- **Dashboard:** `interviews {total, upcoming, next_scheduled_at}`.

## Files to create or modify

Create: `app/models/interview.py`, `app/repositories/interviews_repository.py`,
`app/services/interview_service.py`, `app/schemas/interviews.py`, `app/api/v1/interviews.py`,
`migrations/versions/0010_interviews.py`, `tests/api/test_interviews.py`.

Modify: `app/models/__init__.py`, `app/schemas/career_profile.py` (make the list normaliser
public), `app/api/router.py`, `app/{schemas/dashboard,services/dashboard_service}.py`,
`.claude/{api-spec,database,tasks}.md`.

## Implementation plan

1. Model, migration 0010, `alembic check`.
2. Repository; service; schemas; router; dashboard section.
3. Tests:
   - auth on every route
   - create (unknown application → 404; duplicate round → 409)
   - list normalisation and limits; partial PATCH (round clash, application immutable)
   - details; 404s
   - list filters, `upcoming`, sorts, pagination
   - application delete cascades
   - audit without user text; dashboard section
4. ruff, pytest, a live check; docs and handover.

## Edge cases and security

- PATCH `round` onto its own current value is not a clash.
- PATCH `scheduled_at: null` unschedules; `round` and `interview_type` cannot be null.
- `upcoming` compares with now in UTC; an unscheduled interview is never upcoming.

## Risks

| Risk | Mitigation |
|---|---|
| Deleting an application silently removes its interview notes | Documented in api-spec; the frontend should confirm. A soft delete is a future option |

## Future improvements

- Preparation material (015); an optional application-status nudge on new interviews.
- Interview delete or soft-delete if needed.

## Checklist

- [x] Model, migration 0010, `alembic check`
- [x] Repository, service, schemas, routes, dashboard
- [x] Tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- **`normalise_list`** (was `_normalise_list` in `schemas/career_profile.py`) is now public,
  because interviews reuse it. It is a rename only. The interview lists get their own
  `NoteList` type: 200-character items, against 100 for profile tags.
- **The CHECK on `interview_type`** was split by hand in migration `0010` (E501), as in
  earlier migrations.
- **The application delete code is unchanged.** The database cascade does the work: SQLite
  foreign keys are on, and `Application` has no ORM relationship to interviews that would try
  to null them out.
- **The round-clash error names its field:** the 409 carries a detail on `body.round`.

## Handover

### Summary

Interviews can be added to an application, listed (soonest first, upcoming only, by
application or type), read and updated. Each holds a round, type, optional time, feedback and
three note lists (strengths, weaknesses, next actions). A round is used once per application.
Deleting an application deletes its interviews. The dashboard shows totals, upcoming
interviews and the next one's time. This is the second part of the original task 010.

### Architecture Notes

- **`interview_service`:**
  - Resolves the application through `application_service.get_application` (404).
  - Checks the round with `_check_round_free` (its own id is excluded, so re-sending the same
    round isn't a clash).
  - Never touches the application's status.
- **Round uniqueness:** `UniqueConstraint(application_id, round)` backs the service check.
- **`upcoming`:** compares with now in UTC in the service; the repository receives the moment
  as a filter.
- **Audit:** events hold types, rounds and field names only. The notes may name
  interviewers.

### Database Changes

Migration `0010_interviews` (see [database.md](../database.md)).

### API Changes

- `GET/POST /api/v1/interviews` and `GET/PATCH /api/v1/interviews/{id}`.
- `DELETE /applications/{id}` now also deletes that application's interviews.
- Dashboard overview gains `interviews {total, upcoming, next_scheduled_at}`.
- `POST /interviews/{id}/prepare` stays in 015.

### Frontend Changes

- **Deleting an application:** the confirm dialog should say its interviews are deleted too.
- **Adding an interview:** it doesn't move the application to `interview`. Offer that as a
  separate `PATCH /applications/{id}` (allowed from `applied` and `screening`).
- **Round clash (409):** show it next to the round field.
- **Unscheduling:** send `scheduled_at: null`.

### Test Results

`uv run pytest -q`: 425 passed (128 s; the test-speed branch isn't merged). ruff and
`alembic check`: clean.

The new tests cover:
- **Create:**
  - auth on every route
  - the response with its application
  - list normalisation
  - the application status is unchanged
  - 9 invalid creates
  - unknown application → 404
  - round clash → 409, while another application may reuse the round
- **Read and update:**
  - details and 404
  - partial update and unscheduling
  - round changes (same, taken, free)
  - 4 invalid updates; update 404
- **Audit and delete:**
  - audit without note text; an empty PATCH records nothing
  - application delete cascades
- **List and dashboard:**
  - 7 list cases (default, descending, upcoming, application, type, `updated_at`, round)
  - pagination and bad parameters
  - dashboard section, filled and empty

Live check with uvicorn and a scratch database:
- create a round 1 technical interview in 2 days
- a second round 1 → 409
- PATCH the lists
- `upcoming` total 1
- overview `{"total":1,"upcoming":1,"next_scheduled_at":…}`
- the application is still `applied`
- after deleting the application, the interview is a 404

Files:
- `app/models/{__init__,interview}.py`
- `app/repositories/interviews_repository.py`
- `app/services/{interview_service,dashboard_service}.py`
- `app/schemas/{interviews,dashboard,career_profile}.py`
- `app/api/v1/interviews.py`, `app/api/router.py`
- `migrations/versions/0010_interviews.py`
- `tests/api/test_interviews.py`
- `.claude/{api-spec,database,tasks}.md`

### Future Work

- **Preparation material:** in 015.
- **Status nudge:** optionally suggest moving the application to `interview`.
- **Soft delete:** a soft delete for applications, so their interview notes survive.
- **Test speed:** the suite takes 128 s; the test-speed branch is still unmerged.
