# 016: Job source adapters, deduplication, archiving

Status: ✅ Done.

## Goal

Collect jobs automatically from public sources into the existing jobs table, deduplicated
against manual imports and each other; expire jobs that disappear from their source and
archive feed jobs nobody refreshes; report aggregated market insights.

## Choices (user away; recommended defaults, recorded for review)

- **Sources: Greenhouse and Lever public job-board APIs**, per company board the user adds
  ("feeds"). Both are official, documented, read-only and need no login
  (Greenhouse: `GET https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true`;
  Lever: `GET https://api.lever.co/v0/postings/{site}?mode=json&skip=&limit=`). No scraping,
  no logins, no CAPTCHA, nothing behind robots rules (coding-standards). Verified against the
  official docs in this task; undocumented details (Lever `createdAt` unit, unknown-board
  status code) are not relied on: `published_at` stays null, any 404 means "board not found".
- **Nothing personal is sent**: requests carry only the board name the user configured.
- **Refresh runs in the background** (FastAPI `BackgroundTasks`) and is recorded as a
  collection run; `POST jobs/refresh` returns 202 with the run id; `GET
  jobs/collection-runs/{id}` reads it.
- **Expiry**: after a feed's successful collection, its open (`new`/`active`) jobs it no longer
  lists become `expired` (only if no other feed still lists them). A job seen again while
  `expired` becomes `active`.
- **Archiving**: open jobs whose feed sources were all last seen more than 30 days ago (the
  feed was removed or disabled) become `archived`. Manual-only jobs are never touched.
- **Market insights**: deterministic aggregates over open jobs (count, new in 7 days, top
  skills from descriptions, top locations, top companies, by source). No LLM.
- Salary is not mapped (Greenhouse's list has none; Lever's `salaryRange.interval` values are
  not documented).

## Architecture decisions

- `JobSourceAdapter` protocol (`name`, `collect(board) -> list[CollectedJob]`) in
  `app/integrations/jobs/`; `GreenhouseAdapter`, `LeverAdapter` over an injected
  `httpx.Client` (tests use `httpx.MockTransport`); errors translated at the boundary into
  `JobSourceError(kind: not_found|unavailable|malformed)`. Registry in one place;
  `app.state.job_sources`, dependency `JobSources`.
- HTML descriptions become plain text with the standard library (`html.unescape`,
  `HTMLParser`), capped at the import limit (50,000).
- Board names are validated (`^[A-Za-z0-9_-]{1,100}$`) so they can never alter the URL.
- Models: `job_feeds` (`provider`, `board`, `company_name`, `enabled`, `last_collected_at`,
  `last_status`), `job_collection_runs` (`status running|completed|partial|failed`,
  timestamps, `feed_results JSON`, counts). A feed job's source name is
  `{provider}:{board}`, so expiry is per feed.
- Deduplication reuses `job_service` (URL, then fingerprint); its "touch the source" helper is
  generalised from manual to any source name.
- Only one run at a time (409); a run still `running` after 30 minutes is considered
  abandoned and marked failed.

## API

- `GET/POST jobs/feeds`, `PATCH/DELETE jobs/feeds/{id}`.
- `POST jobs/refresh` (202 `{run_id}`; 409 no enabled feed or a run in progress).
- `GET jobs/collection-runs/{id}`.
- `GET jobs/market-insights`.

## Edge cases

- A failing feed does not stop the others (`partial`); its jobs are not expired.
- A posting with no title or URL is skipped and counted as invalid.
- Re-running is idempotent: the same postings only update `last_seen_at`.

## Security

- No credentials, no personal data in requests; HTTPS only; timeouts; at most 1,000 postings
  per feed. Audit: ids, counts and provider names only.

## Risks

- The public APIs may change shape: adapters validate the shape and report `malformed`
  rather than storing partial data.
- Unspecified rate limits: collection is manual (one refresh, one request per Greenhouse board,
  at most 10 pages per Lever board); scheduling is task 020.

## Checklist

- [x] Adapters and registry
- [x] Models and migration
- [x] Collection service (dedup, expiry, archiving), insights
- [x] Routes
- [x] Tests, ruff, pytest, alembic check
- [x] Live check (no outbound calls)
- [x] Docs and handover

## Deviations

- `INTEGRATION_ERROR` 502 is not used for job sources: collection runs in the background, so
  a source failure is recorded on the run (`feed_results[].error`) and the feed
  (`last_status`, `last_error`). api-spec says so.
- Added `GET/POST/PATCH/DELETE jobs/feeds` and `GET jobs/collection-runs/{id}`: without them
  nothing says what to collect or how a refresh ended.
- `job_service._touch_manual_source` became `_touch_source(source_name)`, shared by import
  and collection; `OPEN_JOB_STATUSES` now comes from `jobs_repository.OPEN_STATUSES`.

## Handover

### Summary

Company job boards on Greenhouse and Lever can be added as feeds. `POST jobs/refresh`
collects them in the background, deduplicated against all jobs, expiring what a board no
longer lists and archiving feed jobs nobody refreshed for 30 days. `GET jobs/market-insights`
returns deterministic aggregates.

### Architecture Notes

- `app/integrations/jobs/`: `base.py` (`CollectedJob`, `JobSourceError`, the adapter
  protocol), `http.py` (one GET, errors translated), `text.py` (stdlib HTML to text),
  `greenhouse.py`, `lever.py`, `registry.py` (`build_job_sources`, shared `httpx.Client`,
  20 s timeout, no redirects). `app.state.job_sources`, dependency `JobSources`; tests swap in
  `tests.fakes.FakeJobSource`.
- `job_collection_service`: `start_refresh` (one run at a time; abandoned runs failed),
  `run_collection` (own session from `app.state.session_factory`; never raises; commits per
  feed so one failure keeps the others' work), expiry per feed via
  `jobs_repository.stale_feed_jobs`, archiving via `unrefreshed_feed_jobs`.
- `job_service.upsert_collected` stores a posting like an import (same dedup); collected text
  is cut to the column sizes; a description-less posting uses its title.
- `market_insights_service`: counts only, `skill_vocabulary.skills_in` for skills.

### Database Changes

Migration `0020_job_feeds`: tables `job_feeds`, `job_collection_runs` (CHECKs autogenerated
with the model's `enum_check`). Round-trip tested; `alembic check` clean.

### API Changes

`GET/POST jobs/feeds`, `PATCH/DELETE jobs/feeds/{id}`, `POST jobs/refresh` (202),
`GET jobs/collection-runs/{id}`, `GET jobs/market-insights`. The job_sources router is
registered before jobs so `/jobs/feeds` is never read as a job id.

### Frontend Changes

New feed management, refresh (poll the run by id until it is not `running`), and market
insights. Jobs may now have `expired`/`archived` status from collection, and sources named
`greenhouse:<board>`/`lever:<board>`.

### Test Results

- `tests/integrations/test_job_sources.py` (12): request URLs and params, HTML to text,
  Lever paging, skipped invalid postings, 404/5xx/non-JSON/wrong shape/connection errors
  translated, for both providers. `httpx.MockTransport`, no network.
- `tests/api/test_job_collection.py` (22): auth, feed CRUD and validation (path-like board
  names refused), dedup against a manual import, idempotent re-run, expiry and reactivation,
  partial and failed runs expire nothing, 30-day archiving that spares manual jobs, one run at
  a time with abandoned runs failed, insights, counts-only audit.
- Full suite 793 passed; ruff clean; migration round-trip; `alembic check` clean.
- Live check (uvicorn, scratch DB at 0020, no feed collected so no outbound call): feed
  201/PATCH/DELETE 204, refresh with no enabled feed 409, bad board 422, insights 200,
  `/jobs/{id}` routing unaffected.

### Future Work

- Scheduled refresh (task 020).
- Lever salary once `salaryRange.interval` values are documented; Lever EU host
  (`api.eu.lever.co`) as a feed option if needed.
- Evaluate newly collected jobs automatically (scoring is deterministic and cheap).
