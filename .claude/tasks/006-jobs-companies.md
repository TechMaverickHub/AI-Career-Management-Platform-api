# 006 — Jobs and companies: manual import, search, details

Status: ✅ Done. Phase P1. Branch `task/006-jobs-companies` off `dev`.

## Goal

Store job descriptions and their companies, entered by hand for now, with deduplication.
Search and read them over the API. This is the data that matching (011) and source adapters
(016) build on.

## Scope

In:
- Models `companies`, `jobs`, `job_sources`; migration `0005`.
- `app/utils/deduplication.py`: URL normalisation and a content fingerprint.
- `POST /jobs/import` (manual JD), `GET /jobs` (search, filters, sorting, pagination),
  `GET /jobs/{id}` (details with sources).
- Audit event `job.imported`; a `jobs` section in the dashboard overview.

Out:
- Match scores (`job_match_scores`, `POST /jobs/{id}/evaluate`, `min_score` filter,
  `jobs/recommendations`): task 011.
- Collection (`jobs/refresh`, `market-insights`) and archiving of expired jobs: task 016.
- Company endpoints: the spec has none. Companies are created through job import.
- Editing or deleting jobs: not in the endpoint inventory; status changes arrive with
  applications (007) and collection (016).

## Assumptions

- A manual import is a JD the user pasted: title, company, description, plus whatever is
  known (location, experience, salary, URL, dates).
- Salaries are whole rupees, with `salary_type` `annual` or `monthly` saying which.

## Architecture decisions

- **Deduplication, in order:**
  1. **By normalised URL**, when a URL is given. Lower-case scheme and host, drop the
     fragment, `utm_*` and other tracking parameters and the trailing slash, sort the query.
     It is matched against every source URL.
  2. **By content fingerprint**: SHA-256 of the company key, title and description,
     case-folded with whitespace collapsed. It is stored on the job (unique), so the same
     JD pasted twice is one job even without a URL.

  A duplicate returns **200** with the existing job and `meta.duplicate: true`, and
  refreshes the source's `last_seen_at`. A new job returns **201** with
  `meta.duplicate: false`. Import is therefore idempotent and safe to retry.
- **Companies** are matched by a key (case-folded, whitespace collapsed; unique), so
  "Acme Corp" and "acme  corp" are one company. A later import fills a missing website or
  industry but never overwrites one.
- **A manual source** is a `job_sources` row with `source_name = "manual"` and the
  normalised URL (or null). Unique `(source_name, source_url)`.
- **Search** uses parameterised `ILIKE` with escaping (`icontains(..., autoescape=True)`):
  `q` searches title and description, and `company` and `location` are substrings. `status`
  filters exactly. `sort` is one of `collected_at`, `published_at`, `title`, with `-` for
  descending; the default is `-collected_at`. Ties break on id, so pages are stable.
- **The list omits the description** (it can be 50,000 characters); details include it.
- Status on import is `new`. The CHECK holds the full lifecycle from the spec (`new`,
  `active`, `applied`, `archived`, `expired`, `manual_review`), because tasks 007 and 016
  set the others.

## Files to create or modify

Create: `app/utils/deduplication.py`, `app/models/{company,job}.py`,
`app/repositories/jobs_repository.py`, `app/services/job_service.py`,
`app/schemas/jobs.py`, `app/api/v1/jobs.py`, `migrations/versions/0005_jobs.py`,
`tests/utils/test_deduplication.py`, `tests/api/test_jobs.py`.

Modify: `app/models/__init__.py`, `app/api/router.py`,
`app/{schemas/dashboard,services/dashboard_service}.py`, `tests/api/test_dashboard.py`,
`.claude/{api-spec,database,tasks}.md`.

## Implementation plan

1. Deduplication helpers with tests.
2. Models, migration 0005, `alembic check`.
3. Repository; service (`import_job`, `search_jobs`, `get_job`); schemas with cross-field
   checks; router.
4. Dashboard `jobs` section: total and count by status.
5. Tests:
   - import 201, then a duplicate 200 by URL variant and by pasted text
   - company reuse and backfill
   - validation (min > max, salary without type, bad URL, unknown field)
   - search filters, `q` with `%` and `_`, sorting, pagination
   - details with sources; 404; auth on every route; audit event
6. ruff, pytest, a live check; docs and handover.

## Edge cases and security

- `q="%"` must match a literal percent sign, not everything (escaped LIKE).
- `job_url` must be `http` or `https`; other schemes (`javascript:`) are rejected.
- An unknown job id → 404 `NOT_FOUND`.
- Limits: title and company 200 characters, location 200, description 1–50,000.

## Risks

| Risk | Mitigation |
|---|---|
| Fingerprint misses a lightly edited repost | Acceptable for manual entry; source adapters (016) add source-level dedup |
| `ILIKE` scans get slow | Fine for hundreds of jobs (about 100 a week); FTS5 if it ever matters |

## Future improvements

- Archive expired jobs and flag inaccessible listings (task 016).
- Company endpoints (credibility, watchlist) when a task needs them.

## Checklist

- [x] Deduplication helpers with tests
- [x] Models, migration 0005, `alembic check`
- [x] Repository, service, schemas, routes
- [x] Dashboard jobs section
- [x] Tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- **`enum_check()` in `models/base.py`.** A second module needed CHECKs over a list of
  values, so the helper replaces the hand-built CHECK in `career_profile.py` too. The SQL is
  identical; `alembic check` is clean.
- **Allowed values are `Literal` types in `models/job.py`** (`JobStatus`, `SalaryType`,
  `EmploymentType`), and the CHECK tuples are derived from them. The API validation and the
  database share one definition.
- **`published_at` and `expires_at` are converted to UTC on input.** The first test run
  returned `+05:30` from import but UTC from later reads, because the session keeps the
  in-memory value after commit. Converting at validation makes every response agree. A
  reversed `published_at`/`expires_at` is also rejected.
- **`NotFoundError` (404, `NOT_FOUND`)** was added to `core/exceptions.py`, with 404 in
  `error_responses`. This is the first resource looked up by id.
- **`JobSearchParams` extends `PageParams`**, so `GET /jobs` has one query model.
- **Duplicate imports are not audited.** Nothing new is created; only `last_seen_at` moves.
- **A duplicate found by content but given a new URL gains that URL as a manual source,** so
  the next import from the URL matches directly.
- **Companies keep the first spelling of the name** (`name`); `name_key` matches.

## Handover

### Summary

Jobs can be imported by hand, deduplicated by normalised URL and by content, searched with
filters, sorting and pagination, and read in full with their sources. Companies are created
and matched by name during import. The dashboard overview has a `jobs` section.

### Architecture Notes

- **`app/utils/deduplication.py`:**
  - `normalise_url`: lower-cases scheme and host; drops the fragment, `utm_*` and click ids,
    and the trailing slash; sorts the query.
  - `normalise_text`: case-folds and collapses whitespace.
  - `fingerprint(*fields)`: SHA-256 with a field separator.

  Source adapters (016) reuse all three.
- **`job_service.import_job` → `(job, duplicate)`:**
  1. Match by any source's URL, then by fingerprint.
  2. On a match, touch or add the manual source.
  3. Otherwise create the company (or reuse it and backfill), the job and its manual source,
     and record a `job.imported` audit event.

  One commit either way.
- **`jobs_repository.search_jobs`:**
  - `icontains(..., autoescape=True)`: bound and escaped, so `%` and `_` are literal.
  - Sorting: `nulls_last`, with `id` as the tie-break.
  - `count_jobs` reuses the same filter builder.
- **The list response omits `description`;** details include it, with sources loaded by
  `selectinload`.

### Database Changes

Migration `0005_jobs`: `companies`, `jobs`, `job_sources` (see [database.md](../database.md)).
`career_profile.py` now builds its CHECK with `enum_check()`; the schema is unchanged.

### API Changes

- `POST /api/v1/jobs/import` (201 new / 200 duplicate), `GET /api/v1/jobs` and
  `GET /api/v1/jobs/{id}`.
- `GET /dashboard/overview` gains `jobs {total, by_status}`.
- New error: 404 `NOT_FOUND`.
- New audit event `job.imported`.

### Frontend Changes

- **Import form:**
  - Title, company and description are required.
  - Send a salary type with any salary.
  - Send datetimes with an offset; they come back in UTC.
  - Treat both 200 and 201 as success, and show "already imported" when
    `meta.duplicate` is true.
- **Job list:** pass the filters, `sort` and the page parameters; fetch `GET /jobs/{id}` for
  the description.
- **Dashboard:** `jobs.by_status` always lists every status.

### Test Results

`uv run pytest -q`: 156 passed in about 30 s. ruff and `alembic check`: clean.

The new tests cover:
- **URL normalisation:** 5 variants of one listing, plus listings that must stay different.
- **Text and fingerprint:** normalisation, and that field boundaries matter.
- **Import:**
  - auth on every route
  - import with every field
  - re-import by URL variant, re-spaced content and reflowed text
  - `last_seen_at` refresh
  - a new URL on content seen before
  - shared and backfilled companies
  - one audit event
- **Validation:** 14 rejected inputs.
- **Search:**
  - 16 filter and sort cases, including `%`, `_` and published-date nulls
  - pagination without the description
  - 4 invalid parameters
- **Details and dashboard:** details, 404 and the dashboard jobs section.

Live check with uvicorn and a scratch database:
- import 201, then the same URL with tracking removed → 200, `duplicate=True`, same id
- `q=rag&location=pun` finds it
- an unknown id gives 404
- overview `jobs.total` is 1

Files:
- `app/utils/deduplication.py`
- `app/models/{__init__,base,career_profile,company,job}.py`
- `app/core/exceptions.py`
- `app/repositories/jobs_repository.py`
- `app/services/{job_service,dashboard_service}.py`
- `app/schemas/{jobs,dashboard,common}.py`
- `app/api/v1/jobs.py`, `app/api/router.py`
- `migrations/versions/0005_jobs.py`
- `tests/utils/test_deduplication.py`, `tests/api/test_jobs.py`
- `.claude/{api-spec,database,tasks}.md`

### Future Work

- **Test speed:** the suite has reached the 30 s point task 004 set. Each API test migrates a
  fresh database and logs in with argon2. Migrating a template database once per session and
  using cheaper argon2 settings in tests would bring it back down.
- **Concurrent imports:** two identical imports at the same moment would fail on the unique
  fingerprint with a 500. That can't happen with one user and a sequential frontend; handle
  it when collection (016) runs in the background.
- **Match scores, `min_score` and recommendations:** task 011.
- **Expiry, archiving and collection:** task 016.
