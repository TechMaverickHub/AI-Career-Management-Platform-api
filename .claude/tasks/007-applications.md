# 007 — Applications CRUD

Status: ✅ Done. Phase P1. Branch `task/007-applications` off `dev`.

## Goal

Track job applications: what was applied to, where it stands, when to follow up. An
application is **recorded, never submitted** by the API.

## Scope

In:
- Model `applications`, migration `0006`.
- `POST/GET /applications`, `GET/PATCH/DELETE /applications/{id}`.
- Status transition rules; the linked job's status follows the application.
- Audit events; an `applications` section in the dashboard overview.
- `company_service`: company matching moves out of `job_service` so both use it.

Out:
- `match_score`: scores arrive in task 011, which adds the column alongside its writer.
- Interviews linked to applications (010); recruiter links (008).
- Any submission to a job site (never).

## Assumptions

- Applications are usually created from an imported job (`job_id`), sometimes for a role
  that was never imported (company name and role typed in).
- The API runs on the user's own machine, so the server's local date is the user's date.
  "Today" defaults use `date.today()`.

## Architecture decisions

- **Create with either `job_id` or `company_name`, not both.**
  - With `job_id`, the company comes from the job, and `role` defaults to the job title.
  - Without it, `company_name` and `role` are required, and the company is found or created
    by name key, the same way import does.
- **One application per job:** `job_id` is unique (nullable). A second one gets 409
  `CONFLICT`, since the user should update the existing application.
- **Dates are calendar dates** (`application_date`, `next_follow_up`), not datetimes: the user
  thinks in days.
- **Status transitions** are a table in the service:

  | From | To |
  |---|---|
  | `planned` | `applied`, `withdrawn` |
  | `applied` | `screening`, `interview`, `offer`, `rejected`, `withdrawn` |
  | `screening` | `interview`, `offer`, `rejected`, `withdrawn` |
  | `interview` | `offer`, `rejected`, `withdrawn` |
  | `offer` | `accepted`, `rejected`, `withdrawn` |
  | `accepted`, `rejected`, `withdrawn` | none (final) |

  - Setting the current status again is a no-op, not an error.
  - A forbidden move is 409 `CONFLICT` on `body.status`, naming the allowed targets. The plan
    said 422; see the deviations.
  - Responses include `allowed_statuses`, so the frontend offers only valid moves.
  - `accepted` is added to the documented list. Without it, an offer the user takes has
    nowhere to go; "withdrawn" would misreport it.
- **Leaving `planned` sets `application_date` to today if none was given.** A create with a
  non-planned status does the same. The date must not be in the future, because an
  application can't have been sent tomorrow.
- **Job status follows.** When a linked application is created or moved to any status other
  than `planned`, the job becomes `applied`. Deleting the application turns an `applied` job
  back to `active`. The job's original status isn't stored, and `active` is the closest true
  state: seen, not applied.
- **Delete is a hard delete** (200 envelope, `data: null`). There is nothing that refers to
  applications yet; task 010 (interviews) revisits this.
- **Audit:**
  - `application.created`
  - `application.status_changed` (metadata `{from, to}`)
  - `application.updated` (other fields; metadata lists the field names)
  - `application.deleted`

  Notes and role text are never in events.
- **List:**
  - Filters `status` and `company` (substring, escaped like jobs), plus `follow_up_due=true`:
    `next_follow_up` ≤ today and not final.
  - `sort`: `updated_at`, `application_date`, `next_follow_up`, `role`, with `-` for
    descending; default `-updated_at`. Nulls last; id breaks ties.

## Files to create or modify

Create: `app/models/application.py`, `app/repositories/applications_repository.py`,
`app/services/{application_service,company_service}.py`, `app/schemas/applications.py`,
`app/api/v1/applications.py`, `migrations/versions/0006_applications.py`,
`tests/api/test_applications.py`, `tests/services/test_application_transitions.py`.

Modify: `app/models/__init__.py`, `app/services/job_service.py` (company matching moves out),
`app/repositories/jobs_repository.py` (the company query moves out),
`app/core/exceptions.py` (`ConflictError`), `app/api/router.py`,
`app/{schemas/dashboard,services/dashboard_service}.py`,
`.claude/{api-spec,database,tasks}.md`.

## Implementation plan

1. `company_service` (find or create, backfill), used by `job_service`; the job tests must
   still pass unchanged.
2. Model, migration 0006, `alembic check`.
3. Repository; service (create, get, list, update, delete, transitions, job sync); schemas;
   router.
4. Dashboard `applications` section: total, by status, follow-ups due.
5. Tests:
   - transition table (every allowed and forbidden pair)
   - create from a job and from a company name, with the role default
   - both or neither of job and company → 422; unknown job → 404; second application → 409
   - date default and no future dates
   - PATCH partial, a forbidden move, a no-op move, and null on a required field
   - job status sync on create, move and delete
   - list filters, follow-up due, sort, pagination
   - audit events without notes text; auth on every route
6. ruff, pytest, a live check; docs and handover.

## Edge cases and security

- PATCH `{"status": null}` or `{"role": null}` → 422; only optional fields accept null.
- PATCH cannot change `job_id` or the company (`extra=forbid`): delete and recreate instead.
- Notes up to 5,000 characters; they stay local and are never audited.

## Risks

| Risk | Mitigation |
|---|---|
| Strict transitions block fixing a mistake (a wrong "rejected") | Delete and recreate; reopening is a future improvement if it proves annoying |
| Deleting the application leaves the job as `active`, not its old status | Documented; status before applying is not interesting enough to store |

## Future improvements

- Reopen a final status; a status history table if analytics (015) need durations.
- `match_score` (011); interviews per application (010).

## Checklist

- [x] company_service extracted, job tests green
- [x] Model, migration 0006, `alembic check`
- [x] Repository, service, schemas, routes
- [x] Dashboard applications section
- [x] Tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- **Forbidden status moves are 409 `CONFLICT`, not 422.** The api-spec error table already
  assigns "invalid state transition" to `CONFLICT`. `ConflictError` gained an optional
  field/detail, so the response still names `body.status` and the allowed moves.
- **Only "sent" statuses mark the job `applied` and default the date.** The plan said "any
  status other than planned". But `planned → withdrawn` never sent anything, so withdrawn is
  excluded too (`SENT_STATUSES`). Withdrawing after applying keeps the job `applied` and the
  date set.
- **The transition table lives in `models/application.py`,** beside the status `Literal`. The
  service enforces it, and `ApplicationResponse.allowed_statuses` is a computed field reading
  it. That keeps one definition with no schema → service import.
- **`companies_repository`** holds the company query that was in `jobs_repository`.
  `company_service.find_or_create` replaced `job_service._company_for`; the job tests passed
  unchanged.
- **Process slip:** the models `__init__` write was refused (file not read first), so the first
  autogenerate produced an empty `0006` and applied it to `data/career.db`. It was
  downgraded to `0005` and deleted before the real `0006` was generated. The local database
  is now at the real `0006`.

## Handover

### Summary

Applications can be recorded, from an imported job or for a role typed in. They can be read,
listed with filters, sorts and a follow-up-due filter, updated partially, and deleted. Status
follows a fixed lifecycle (responses list the allowed next statuses), and a linked job's status
follows its application. The dashboard has an `applications` section.

### Architecture Notes

- **`application_service`:**
  - **Create:** resolves job (404) or company (find-or-create). It refuses a second
    application for a job (409), defaults the role and date, then syncs the job.
  - **Update:** `check_transition` runs before any field is set, so a refused request
    changes nothing. A status change records `status_changed {from, to}`; other fields record
    `updated {fields}`.
  - **Delete:** a hard delete; it calls `job_service.unmark_applied`.
  - **`today()`:** `date.today()`, which is the user's date because the API runs locally.
- **`company_service`:** `company_key`, `find_or_create` (backfill, never overwrite), shared
  by jobs and applications.
- **`applications_repository`:** the same filter, sort, count pattern as jobs (escaped
  `icontains`, `nulls_last`, `id` tie-break).

### Database Changes

Migration `0006_applications` (see [database.md](../database.md)). `accepted` is added to the
documented status list. `match_score` is left to task 011.

### API Changes

- `GET/POST /api/v1/applications`, `GET/PATCH/DELETE /api/v1/applications/{id}`.
- Dashboard overview gains `applications {total, by_status, follow_ups_due}`.
- `CONFLICT` now carries field details for state conflicts.

### Frontend Changes

- **Create form:** pick a job, or type company and role; never both.
- **Status control:** offer only `allowed_statuses`. Handle 409 by showing
  `error.details[0].message`.
- **PATCH semantics:** omit a field to keep it, send `null` to clear an optional one.
- **Follow-ups:** use `follow_up_due=true`; the dashboard shows the count.
- **Job pages:** a job's status may change to `applied` or `active` after application
  actions; refetch it.

### Test Results

`uv run pytest -q`: 261 passed in about 42 s. ruff and `alembic check`: clean.

The new tests cover:
- **Lifecycle:** all 64 status pairs, the open/final partition, and error messages.
- **API create:**
  - auth on every route
  - from a job, and from a typed-in company (one company kept)
  - 9 invalid creates
  - 404 unknown job and 409 second application
- **API update and delete:**
  - partial patch and clearing a field
  - 4 invalid patches
  - 409 forbidden move that changes nothing
  - first sent date kept; 404 on get, patch and delete
- **Job sync:** sending marks the job `applied`; delete reverts it; withdrawing a planned
  application doesn't.
- **Audit:** the event sequence, with no role or notes text stored.
- **List and dashboard:** 9 filter and sort cases, pagination and bad parameters, and the
  dashboard section.

Live check with uvicorn and a scratch database:
- create from a job → `planned`, allowed `applied,withdrawn`
- patch `applied` → today's date, and the job becomes `applied`
- applied → planned is refused with the allowed moves
- overview counts it
- delete → the job is `active`

Files:
- `app/models/{__init__,application}.py`
- `app/core/exceptions.py`
- `app/repositories/{applications_repository,companies_repository,jobs_repository}.py`
- `app/services/{application_service,company_service,job_service,dashboard_service}.py`
- `app/schemas/{applications,dashboard}.py`
- `app/api/v1/applications.py`, `app/api/router.py`
- `migrations/versions/0006_applications.py`
- `tests/api/test_applications.py`, `tests/services/test_application_transitions.py`
- `.claude/{api-spec,database,tasks}.md`

### Future Work

- **Test speed:** about 42 s now (see 006). A session-wide migrated template database and
  cheaper test hashing are worth doing before the suite grows further.
- **Reopening:** reopen a final status, and keep a status history if analytics (015) need
  durations.
- **Later links:** interviews linked to applications (010) will need a delete rule (restrict
  or cascade); `match_score` arrives in 011.
