# 008 — Recruiters and interactions

Status: ✅ Done. Phase P1. Branch `task/008-recruiters` off `dev`.

## Goal

Keep recruiter contacts and a history of interactions with each, locally. Recruiter contact
details and conversations are among the most private data in the system: they never leave
the machine, and never appear in logs or audit events.

## Scope

In:
- Models `recruiters`, `recruiter_interactions`; migration `0007`.
- `GET/POST /recruiters`, `PATCH /recruiters/{id}`, `POST/GET /recruiters/{id}/interactions`.
- Audit events with no personal data.

Out:
- `extracted_actions` and `confirmation_status`. They hold the recruiter agent's (task 015)
  suggested follow-ups and the user's confirmation of them; they arrive with the agent that
  writes them.
- Sending messages to recruiters: never automatic. Drafts and approval come with agents (015).
- Recruiter detail and delete endpoints: not in the endpoint inventory. The list returns every
  field.
- A dashboard section: no figure is asked for yet. Recruiter follow-ups can join the
  dashboard when the frontend asks.

## Assumptions

- A recruiter optionally belongs to a company. Companies come from the shared
  `company_service`, so "Acme Corp" here is the same company as on jobs and applications.
- An interaction records something that already happened: a call, an email, a message, a
  meeting.

## Architecture decisions

- **`company_id` FK (nullable)** instead of a free-text `company` column. Input is
  `company_name`, matched by `company_service.find_or_create`, with one company list across
  the app. PATCH `company_name: null` unlinks.
- **Contact checks without new packages.** `email` (≤ 254) must look like `local@domain.tld`.
  `phone` (≤ 30) allows digits, spaces, `+ - ( ) .` and must have 6–15 digits. These are
  plausibility checks for typos, not verification. Both are optional.
- **`last_contacted_at` on the recruiter**, kept as the latest interaction's date when an
  interaction is added. It is stored, not computed, so the list can sort by it cheaply.
- **Interactions:**
  - `interaction_type` CHECK `email|call|message|meeting|other`.
  - `message` (≤ 10,000; the content or a summary, local only).
  - `interaction_date` (aware datetime). It defaults to now and must not be more than 5
    minutes in the future, a tolerance for clock skew; it records what happened.
  - `next_follow_up` (date).
  - Interactions are append-only in this task: there is no edit or delete endpoint.
- **List recruiters:** `q` (name substring), `company` (substring), and `sort` one of `name`,
  `last_contacted_at`, `updated_at`, with `-` for descending; the default is
  `-last_contacted_at`. Nulls last; paginated.
- **List interactions:** newest `interaction_date` first, paginated. An unknown recruiter
  gives 404.
- **Audit:** `recruiter.created`, `recruiter.updated` (metadata: changed field *names*), and
  `recruiter.interaction_added` (metadata: `interaction_type`). Never name, email, phone,
  notes or message.

## Files to create or modify

Create: `app/models/recruiter.py`, `app/repositories/recruiters_repository.py`,
`app/services/recruiter_service.py`, `app/schemas/recruiters.py`, `app/api/v1/recruiters.py`,
`migrations/versions/0007_recruiters.py`, `tests/api/test_recruiters.py`.

Modify: `app/models/__init__.py`, `app/api/router.py`, `.claude/{api-spec,database,tasks}.md`.

## Implementation plan

1. Model, migration 0007, `alembic check`.
2. Repository; service (create, update, list, add interaction, list interactions); schemas;
   router.
3. Tests:
   - auth on every route
   - create with and without a company (shared with jobs)
   - contact validation: emails, phones, and that errors don't echo the input
   - PATCH partial, null clears or unlinks, and `name: null` is rejected
   - interactions: default date, future rejected, `last_contacted_at` only moves forward, order,
     pagination, 404, cascade
   - list filters and sorting
   - audit events contain no personal data
4. ruff, pytest, a live check; docs and handover.

## Edge cases and security

- A validation error must not echo the email or phone back: the existing handler returns
  field and message only. A test checks it.
- Adding an older interaction (back-filling history) must not move `last_contacted_at`
  backwards.
- Notes and messages may contain anything (salary talk, names). They stay in SQLite and appear
  only in this API's responses.

## Risks

| Risk | Mitigation |
|---|---|
| A later feature sends recruiter data to an LLM | `database.md` and `architecture.md` already forbid it; the model docstring repeats it; the recruiter agent (015) must work from sanitized summaries |
| Email or phone checks reject a real format | They are loose on purpose and optional; the user can keep details in notes |

## Future improvements

- `extracted_actions` and `confirmation_status` with the recruiter agent (015).
- Linking interactions to applications; recruiter follow-ups on the dashboard.

## Checklist

- [x] Model, migration 0007, `alembic check`
- [x] Repository, service, schemas, routes
- [x] Tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- None in behaviour.
- **Reuse:** `UtcDatetime` and `CompanySummary` come from `app/schemas/jobs.py` rather than
  being redefined.
- **Tests:** the cascade test deletes through the ORM session, since there is no delete
  endpoint.

## Handover

### Summary

Recruiters can be added with optional company, email, phone and notes, listed with filters
and sorting, and updated partially. Interactions (email, call, message, meeting, other) are
logged per recruiter and listed newest first; logging one keeps `last_contacted_at` current.
Nothing contacts anyone, and no recruiter data reaches logs or audit events.

### Architecture Notes

- **`recruiter_service`:**
  - `create_recruiter` and `update_recruiter`: company through
    `company_service.find_or_create`; `null` unlinks.
  - `add_interaction`: refuses anything more than 5 minutes in the future and moves
    `last_contacted_at` forward only.
  - `list_interactions`: 404 for an unknown recruiter.
- **Audit metadata:** only field names and the interaction type. A test and the live check
  confirm that no name, email, phone, note or message is stored or logged.
- **Contact checks:** plausibility regexes in `app/schemas/recruiters.py`, with no new
  dependency.
- **List query:** an outer join on company, so recruiters without one still appear; escaped
  `icontains`; `nulls_last` with an `id` tie-break.

### Database Changes

Migration `0007_recruiters`: `recruiters`, `recruiter_interactions` (see
[database.md](../database.md)).

### API Changes

`GET/POST /api/v1/recruiters`, `PATCH /api/v1/recruiters/{id}` and
`GET/POST /api/v1/recruiters/{id}/interactions` (contracts in [api-spec.md](../api-spec.md)).

### Frontend Changes

- **Recruiter pages:** the list already has every field, so there is no detail endpoint.
- **Contact fields:** optional; show `error.details[0].message` on a format error.
- **Interaction form:** send datetimes with an offset, or omit the date for "now".
- **Default sort:** most recently contacted first.

### Test Results

`uv run pytest -q`: 308 passed (66 s while another session's test run shared the machine).
ruff and `alembic check`: clean.

The new tests cover:
- **Recruiter create and update:**
  - auth on every route
  - create with a shared company, and without one
  - 9 invalid inputs, with no echo of contact values; 4 accepted phone formats
  - partial PATCH with clear and unlink, a company move, 3 invalid patches, and 404s
- **Interactions:**
  - default time and `last_contacted_at`
  - back-filled history doesn't move it backwards
  - 5 invalid interactions; future rejected, 2-minute skew allowed
  - newest first with pagination
  - cascade delete
- **List and audit:**
  - 9 filter and sort cases, including literal `%` and `_`
  - pagination and bad parameters
  - audit events without personal data

Live check with uvicorn and a scratch database:
- create with a company
- call logged → `last_contacted_at` set
- list filter works
- a bad email gets a field error without the value
- activity shows `{"interaction_type":"call"}`
- the server log has no email or phone

Files:
- `app/models/{__init__,recruiter}.py`
- `app/repositories/recruiters_repository.py`
- `app/services/recruiter_service.py`
- `app/schemas/recruiters.py`
- `app/api/v1/recruiters.py`, `app/api/router.py`
- `migrations/versions/0007_recruiters.py`
- `tests/api/test_recruiters.py`
- `.claude/{api-spec,database,tasks}.md`

### Future Work

- `extracted_actions` and `confirmation_status` with the recruiter agent (015); message
  drafts go through approval, never sent automatically.
- Link interactions to applications; recruiter follow-ups on the dashboard; edit or delete
  interactions if needed.
