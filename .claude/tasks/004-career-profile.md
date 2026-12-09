# 004 — Career profile and snapshots

Status: ✅ Done. Phase P1. Branch `task/004-career-profile` off `dev`.

## Goal

The user's single career profile (target roles, experience, locations, company types,
salaries, goals), editable over the API, with a versioned history of **sanitized** snapshots
that later tasks (profile optimizer, sync) can use without touching private data.

## Scope

In:
- Models `career_profiles` and `profile_snapshots`, migration `0003`.
- `app/utils/sanitization.py`: `sanitize_text()`, the single gate for text that may leave
  the machine. It masks emails, URLs and phone numbers.
- Pagination: `PageParams` dependency and `PageMeta` in `app/schemas/common.py` (first list
  endpoint).
- `GET /career-profile`, `PUT /career-profile`, `POST /career-profile/import`,
  `GET /career-profile/snapshots`, all requiring `CurrentUser`.

Out: Naukri capture (snapshot source `naukri`, task 019), optimizer snapshots (task 012),
audit events (task 005), file uploads (resume parsing is not in this task).

## Assumptions

- One profile row (single user). `GET` creates an empty profile on first read, as the API
  index says, so clients never handle "no profile".
- Salaries are whole rupees per year (`int`). There is no currency field; the spec assumes
  the Indian market (Naukri).
- `import` takes the same body as `PUT` (a full profile) and differs only in the snapshot
  `source`. It is the entry point for data prepared elsewhere, such as a sanitized export.
  Whatever arrives still goes through the same validation and sanitization.

## Architecture decisions

- **Snapshot content is derived, never trusted.** `build_snapshot_content(profile)` keeps
  target roles, experience, locations and company types, and runs `career_goals` through
  `sanitize_text`. It **excludes** `current_salary` and `expected_salary`. Snapshots are what
  may later be sent to an LLM or GitHub, so private fields must never enter them.
- **A snapshot is written only when its content changes.** Repeating the same `PUT` adds no
  version. A salary-only change adds none either, by design: salaries are not in snapshots.
- **`profile_version`** = latest + 1, unique in the database. With one user and SQLite
  serialising writes, a race is impossible in practice; the unique constraint still turns
  one into an error instead of a duplicate.
- **List normalisation** for roles, locations and company types: trimmed, blanks rejected,
  case-insensitive duplicates dropped (first spelling kept), at most 20 items of at most 100
  characters each. That keeps matching (task 011) from seeing "Bangalore" twice.
- **Sanitization patterns:** emails → `[email]`; `http(s)://` and `www.` URLs → `[url]`;
  phone numbers (a run of at least 10 digits, allowing `+`, spaces, dots, dashes and
  parentheses) → `[phone]`. Years ("2020–2024") and salary figures ("12 LPA") stay, because
  they have fewer than 10 digits. A regex gate is a floor, not a guarantee; it is documented
  as such.
- **Response for `PUT` and `import`:** the profile, with `meta.snapshot_version`: the new
  version, or null when nothing changed.
- **Pagination contract** (from api-spec): `page` ≥ 1, `page_size` 1–100 (default 20),
  `meta: {page, page_size, total}`. Snapshots are listed newest first.

## Files to create or modify

Create: `app/utils/{__init__,sanitization}.py`, `app/models/career_profile.py`,
`app/repositories/career_profile_repository.py`, `app/services/career_profile_service.py`,
`app/schemas/career_profile.py`, `app/api/v1/career_profile.py`,
`migrations/versions/0003_career_profile.py`, `tests/utils/test_sanitization.py`,
`tests/api/test_career_profile.py`.

Modify: `app/models/__init__.py`, `app/schemas/common.py`, `app/api/router.py`,
`.claude/{api-spec,database,tasks}.md`.

## Implementation plan

1. `sanitize_text` with tests: emails, URLs, Indian and international phones; years,
   salaries and ordinary numbers left alone.
2. `PageParams` / `PageMeta`.
3. Models, migration `0003` (autogenerate), `alembic check`.
4. Repository, then the service (`get_or_create_profile`, `replace_profile`,
   `list_snapshots`, `build_snapshot_content`).
5. Schemas with list normalisation and limits; router.
6. API tests: 401 without a token, empty profile on first `GET`, `PUT` round trip, a
   snapshot only on change, salaries absent from snapshots, emails and phones masked in
   snapshot goals, `import` source, normalisation, validation limits, pagination and order.
7. ruff, pytest, a live check; docs and handover.

## Edge cases and security

- `PUT` with an unknown field → 422 (`extra="forbid"`): a typo must not be silently ignored.
- `experience_years` 0–60 with at most one decimal place (e.g. 6.5).
- Salaries 0 to 100,000,000 (₹10 crore), optional.
- `career_goals` up to 2,000 characters. The profile keeps the original; only the snapshot
  is sanitized, because it is the user's own data shown to the user.
- `page` beyond the end returns an empty list with the true `total`.

## Risks

| Risk | Mitigation |
|---|---|
| Regex sanitization misses a format | Tests per pattern; the AI tasks add a second check before sending |
| Snapshot growth | One row per content change only; small JSON |

## Future improvements

- Snapshot sources `naukri` (task 019) and `optimizer` (task 012); they extend the `CHECK`
  in a batch migration.
- Name detection in free text (no reliable regex; consider when AI input arrives in task 013).

## Checklist

- [x] Sanitization with tests
- [x] Pagination schema
- [x] Models, migration 0003, `alembic check`
- [x] Repository, service, schemas, routes
- [x] API tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- **Phone pattern allows up to two separators between digits**, so `(080) 4123-4567` is
  caught: `)` and a space sit together.
- **"One decimal place" is a validator, not `Field(multiple_of=0.1)`.** Float remainders
  would reject valid values such as 6.3.
- **Snapshot `source` CHECK allows only `manual` and `import`.** Later sources are added by
  the tasks that create them, rather than documenting values nothing writes yet.

## Handover

### Summary

The single career profile can be read (created empty on first read), replaced with `PUT`,
or replaced through `import`. Every change to its shareable content writes a sanitized,
versioned snapshot without salaries. Snapshots are listed with the project's first
pagination.

### Architecture Notes

- `app/utils/sanitization.py` → `sanitize_text`: emails, URLs, and phone numbers of 10+
  digits are masked. It is tested on Indian mobiles, landlines and US numbers; years, dates,
  versions and salary figures are left alone. It does not detect names.
- `career_profile_service.build_snapshot_content` is the one place deciding what a snapshot
  holds. Salaries are excluded and goals are sanitized; the profile itself keeps the
  original text.
- A snapshot is written only when its content differs from the latest one; `profile_version`
  is unique.
- `PageParams` / `Pagination` (query model, `page` ≥ 1, `page_size` 1–100) and
  `page_meta()` in `app/schemas/common.py` are for every later list endpoint.
- All routes depend on `CurrentUser`.

### Database Changes

Migration `0003_career_profile`: `career_profiles` and `profile_snapshots` (see
[database.md](../database.md)).

### API Changes

`GET/PUT /api/v1/career-profile`, `POST /api/v1/career-profile/import` and
`GET /api/v1/career-profile/snapshots`. Contracts are in [api-spec.md](../api-spec.md).

### Frontend Changes

- The profile form sends the whole profile on save (`PUT` is a full replacement).
- `meta.snapshot_version` tells whether a new version was recorded.
- Lists come back normalised (trimmed, deduplicated), so re-render from the response.
- Lists use `?page=&page_size=` and read `meta.total`.

### Test Results

`uv run pytest -q`: 86 passed in about 12 s. ruff and `alembic check`: clean.

The new tests cover:
- sanitization: 7 masked formats and 5 left alone
- every route requires a token
- an empty profile on first read
- `PUT` round trip and full replacement
- snapshots hold no salaries and mask goals; the profile keeps the original goals
- no snapshot for identical or salary-only changes
- the `import` source
- list normalisation
- 7 validation failures
- pagination order, pages, beyond the end and limits

Live check with uvicorn and a scratch database: `PUT` → `snapshot_version` 1; the snapshot
shows `[email]` in the goals and no salary.

Files: `app/utils/{__init__,sanitization}.py`, `app/models/{__init__,career_profile}.py`,
`app/repositories/career_profile_repository.py`, `app/services/career_profile_service.py`,
`app/schemas/{career_profile,common}.py`, `app/api/v1/career_profile.py`,
`app/api/router.py`, `migrations/versions/0003_career_profile.py`,
`tests/utils/{__init__,test_sanitization}.py`, `tests/api/test_career_profile.py`,
`.claude/{api-spec,architecture,database,tasks}.md`.

### Future Work

- The suite slows as more tests log in (argon2 runs about 0.1–0.3 s per login). If it passes
  about 30 s, use cheaper argon2 parameters in tests through a hasher dependency.
- Name detection in free text (task 013, before LLM calls).
