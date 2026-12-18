# AI Career Management Platform API — Endpoint Index

A compact index. The machine contract is the live OpenAPI schema at `/openapi.json` (Swagger
UI at `/docs`). Update both when an endpoint changes.

Base URL: `http://127.0.0.1:8000/api/v1` locally, `https://<service>.onrender.com/api/v1`
hosted (task 022; `/docs` and `/openapi.json` are off there, `DOCS_ENABLED=false`). Single user: every endpoint except `auth/login` and
the health checks needs `Authorization: Bearer <token>`. The Task column names the task that
builds the endpoint; ✅ marks endpoints that exist.

Every response carries an `X-Request-ID` header, matching the `request_id` in the log lines.

## Response envelope

Success:

```json
{"success": true, "data": {}, "message": "Operation completed", "meta": {}}
```

Lists put `{page, page_size, total}` in `meta`. Failure:

```json
{"success": false, "error": {"code": "VALIDATION_ERROR", "message": "Invalid request", "details": []}}
```

`details` is a list of `{field, message}` for validation errors, otherwise empty.

## Conventions

- Pagination `page` (from 1) and `page_size` (1–100, default 20); `sort` (`field` or `-field`);
  `q` for text search; module-specific filters as query parameters.
- Timestamps are ISO 8601 UTC. IDs are UUID strings.
- A request with an unknown field is a 422 (`extra="forbid"`).
- Sensitive career actions never take effect from one call: they create a draft that needs an
  approval.

## auth
| Method | Path | Notes | Task |
|---|---|---|---|
| POST | `auth/login` | public; JSON `{username (1–50, case-insensitive), password (1–128)}` → `{access_token, token_type: "bearer", expires_in}` (seconds, 3600 default). Same 401 `INVALID_CREDENTIALS` for unknown user and wrong password. 5 failures per username in 5 min → 429 `RATE_LIMITED` + `Retry-After` | 003 ✅ |
| POST | `auth/logout` | revokes the current token (its `jti`) until it expires; other tokens stay valid; `data: null` | 003 ✅ |
| GET | `auth/me` | `{id, username}` | 003 ✅ |
| POST | `auth/change-password` | `{current_password, new_password (12–128, different)}`; revokes **every** existing token, so log in again; `data: null`. Wrong current password or unchanged password → 422 on that field (not 401: the session is still valid) | 003 ✅ |

The user is created by a CLI command (`uv run python -m app.cli create-user --username <name>`,
password prompted twice; refuses a second user), not over HTTP. Usernames are 3–50
characters `[a-z0-9._-]`, stored lower-case. A 401 `NOT_AUTHENTICATED` carries
`WWW-Authenticate: Bearer` and the same message for every cause (missing, invalid, expired,
revoked). Protected routers depend on `CurrentUser` (`app/core/dependencies.py`).

## dashboard
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `dashboard/overview` | `{profile: {completeness_percent, missing_fields[], latest_snapshot_version, updated_at}, activity: {events_last_7_days, last_login_at}, jobs: {total, by_status: {<every status>: n}}, applications: {total, by_status, follow_ups_due}, skills: {total, verified}, learning: {by_status, hours_total}, interviews: {total, upcoming, next_scheduled_at}, notifications: {unread}}` (`jobs` added in 006, `applications` in 007, `skills` in 009, `learning` in 010a, `interviews` in 010b, `notifications` in 010c). Read-only: never creates the profile. Completeness counts 6 fields (roles, experience, locations, company types, expected salary, goals). Later tasks add sections (applications, jobs, approvals, notifications); the response only grows | 005 ✅ |
| GET | `dashboard/activity` | Audit events, newest first, paginated: `[{id, event_type, entity_type, entity_id, summary, metadata, created_at}]`. Event types so far: `auth.login`, `auth.login_failed`, `auth.logout`, `auth.password_changed`, `career_profile.updated`, `career_profile.imported`, `job.imported` (006; new jobs only, not duplicates) | 005 ✅ |
| GET | `dashboard/health` | `{status: ok\|degraded, database: "ok", migrations: {current, head, up_to_date}, version}`; `degraded` (200) when the database is behind the code's migrations. Since 013 also `providers: {groq, ollama: configured\|not_configured}` (configuration only, no network; live status is `settings/providers`) | 005 ✅, 013 ✅ |

## career-profile
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `career-profile` | The single profile `{id, target_roles[], experience_years, preferred_locations[], preferred_company_types[], current_salary, expected_salary, career_goals, created_at, updated_at}`; created empty on first read | 004 ✅ |
| PUT | `career-profile` | Full replacement (omitted fields become empty/null). Body: lists ≤ 20 items of ≤ 100 chars (trimmed, case-insensitive duplicates dropped), `experience_years` 0–60 with one decimal, salaries 0–100,000,000 (₹/year), `career_goals` ≤ 2,000 chars. `meta.snapshot_version`: new snapshot version, or null when the sanitized content is unchanged | 004 ✅ |
| POST | `career-profile/import` | Same body and response as PUT; the snapshot's `source` is `import` | 004 ✅ |
| GET | `career-profile/snapshots` | Paginated, newest first: `[{id, profile_version, source, captured_at, sanitized_content}]`. Content holds roles, experience, locations, company types and sanitized goals; **never salaries** | 004 ✅ |

## profile-optimizer
| Method | Path | Notes | Task |
|---|---|---|---|
| POST | `profile-optimizer/evaluate` | 200 `{created: [Recommendation], superseded, unchanged, missing_profile_fields}`. Evidence-only rules `rules-1.0`: `key_skills` (your skills, verified first, then by how many scored jobs matched them, then name; max 20; confidence = verified share) and `headline` (`{first target role} \| {n} years \| {up to 3 verified skills}`, ≤ 250 chars; needs a target role; confidence 50 + 25 experience + 25 verified skill). An identical pending suggestion is kept (`unchanged`), a different one supersedes it, one equal to the last approved content is not created. Empty career-profile fields are listed, not recommended | 012 ✅ |
| GET | `profile-optimizer/recommendations` | Paginated, newest first; filters `status` (`pending|approved|rejected|superseded|expired`), `section` (`key_skills|headline|verified_skill|career_memory`). Pending ones past `expires_at` turn `expired` | 012 ✅ |
| GET | `profile-optimizer/recommendations/{id}` | Recommendation plus `decisions [{decision, edited_content, decided_at, decided_by}]` and `update {id, status, queued_at, created_at}` or null. 404 | 012 ✅ |
| POST | `profile-optimizer/recommendations/{id}/approve` | Pending only (else 409 `CONFLICT`, `details[0].message` = current status). `key_skills`/`headline`: creates a queue item, `queued` if none was queued today (local day), else `approved` (waiting). `verified_skill`: applies `proposed_changes` to the skill (409 if the name is taken now, 404 if the skill is gone); nothing is queued. `career_memory` (014b): a proposal becomes `active` (reject: `rejected`); an update applies kind/content and bumps `version`; if the memory came from a paused assistant run, a linked `memory_decision` run records it and the paused run completes once nothing it proposed is pending. Reject runs the same per-section handler. Nothing is sent to Naukri | 012 ✅, 014b ✅, 019 |
| POST | `profile-optimizer/recommendations/{id}/reject` | Pending only (409 otherwise) | 012 ✅ |
| POST | `profile-optimizer/recommendations/{id}/edit` | `{suggested_content}` (1–2000 chars; headline ≤ 250 → 422). Replaces the suggestion, restarts the 14-day expiry, stays `pending` until approved. `verified_skill` and `career_memory` (structured changes) → 409 | 012 ✅, 014b ✅ |
| POST | `profile-optimizer/recommendations/{id}/alternative` | **201**, `RecommendationDetail`. The LLM writes a different headline or key-skills list under the `rules-1.0` evidence rules: a headline names only verified skills, target roles and the experience figure (every number from the facts, ≤ 250 chars); key skills are only your skills (1–20, no repeats, your spelling). Must differ from the current text. The result is a new pending recommendation (`prompt_version` `profile_alternative/v1`, the original's confidence, evidence + `{alternative_to, run_id}`) that supersedes this one. Facts: section, current text, target roles, experience, skills with verified flag and job demand (no salary, no goals). Agent run `profile`/`alternative`. Only pending `headline`/`key_skills` (409, `details[0].message` = status or section); 404; 503 with `run_id` leaves it pending | 015d ✅ |
| GET | `profile-optimizer/updates` | The Naukri update queue, paginated, newest first; filter `status` (any state below). `[UpdateResponse]`: `{id, recommendation_id, section, approved_content, status, queued_at, created_at, processed_at, failure_reason, verifications [{id, screenshot_sha256, screenshot_ref, content_matched, captured_at, created_at}]}` | 019 ✅ |
| GET | `profile-optimizer/updates/next` | For the Windows helper. Expires `approved`/`queued` updates approved more than 14 days ago (`expired`), promotes the oldest `approved` to `queued` if nothing was queued today (local day) and nothing is in progress, and returns the oldest `queued` update or `data: null` | 019 ✅ |
| GET | `profile-optimizer/updates/{id}` | One update. 404 | 019 ✅ |
| POST | `profile-optimizer/updates/{id}/start` | Helper claims it: `queued` → `local_revalidation` (atomic; a second claim is 409), then revalidated: `stale` if the recommendation is no longer approved or a newer approved update for the section is alive; `expired` if approved more than 14 days ago | 019 ✅ |
| POST | `profile-optimizer/updates/{id}/filled` | Helper put the content in the form (never Save): `local_revalidation` → `ready_for_review` | 019 ✅ |
| POST | `profile-optimizer/updates/{id}/saved` | The **user** clicked Save on Naukri: `ready_for_review` → `user_saved` | 019 ✅ |
| POST | `profile-optimizer/updates/{id}/verification` | **201**. `{screenshot_sha256 (64 lowercase hex), screenshot_ref? (≤ 500, a local file name), content_matched, captured_at (offset required)}`: `user_saved` → `verified`, or `failed` on a mismatch. Metadata only; no image is accepted (the screenshot stays on the machine) | 019 ✅ |
| POST | `profile-optimizer/updates/{id}/challenge` | `{kind: captcha\|otp\|login\|unexpected}`: in progress (`local_revalidation`, `ready_for_review`, `user_saved`) → `manual_action_required`; the update is kept and a high-priority `naukri_action_required` notification is created. Never bypassed | 019 ✅ |
| POST | `profile-optimizer/updates/{id}/fail` | `{reason}` (sanitized, ≤ 500 kept): in progress → `failed` | 019 ✅ |
| POST | `profile-optimizer/updates/{id}/retry` | `manual_action_required` or `failed` → `queued` (`queued_at` now, reason cleared) | 019 ✅ |
| POST | `profile-optimizer/updates/{id}/cancel` | `approved`, `queued`, `ready_for_review` or `manual_action_required` → `rejected` | 019 ✅ |

Every queue action other than those listed for a status is 409 `CONFLICT` (`details[0].message` = current status); 404 for an unknown id. Each move is audited as `profile_update.transitioned` (`{from, to, action}`). `verified`, `rejected`, `stale`, `expired` are final. Nothing calls Naukri.

## jobs
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `jobs` | Search, paginated: `q` (title and description), `company`, `location` (case-insensitive substrings; `%` and `_` are literal), `status`; `sort` one of `collected_at`, `published_at`, `title`, `match_score` (unscored last), `-` prefix for descending, default `-collected_at`; jobs without `published_at` sort last. Items: the job without `description`, with `company {id, name, website, industry}`. Each item also has `match_score` (the latest overall score, null until evaluated). `min_score` (0–100) keeps jobs whose latest score is at least that; unscored jobs are left out (011) | 006 ✅, 011 ✅ |
| GET | `jobs/{id}` | The job with `description`, `sources [{source_name, source_url, first_seen_at, last_seen_at}]`, timestamps; 404 `NOT_FOUND`. Also `match_score` and `latest_match` (the full score below, or null) (011) | 006 ✅ |
| POST | `jobs/import` | Manual JD. Required `title`, `company_name` (≤ 200), `description` (≤ 50,000); optional `company_website`, `company_industry`, `location`, `experience_min/max` (0–60), `salary_min/max` (₹, `salary_type` `annual\|monthly` required with either), `employment_type`, `job_url` (http/https only), `published_at`, `expires_at` (offset required; returned in UTC). Ranges must not be reversed. **201** new job, `meta.duplicate: false`; **200** existing job, `meta.duplicate: true`, when the normalised URL or the content (company, title, description, ignoring case and spacing) was imported before | 006 ✅ |
| POST | `jobs/{id}/evaluate` | **201**. Scores the job against the profile and skills and stores a new score (history is kept; the newest is current). `data`: `{id, job_id, overall_score, band (strong\|suitable\|secondary), is_stretch, technical_fit, experience_fit, role_relevance, location_fit, salary_fit, company_quality, matched_skills[], missing_skills[], uncertainty[{factor, reason}], explanation (null until `POST jobs/{id}/explain`; a new evaluation starts null), scoring_model_version, evaluated_at}`. Rules: [tasks/011-job-matching.md](tasks/011-job-matching.md). Does not create the profile. 404 | 011 ✅ |
| POST | `jobs/{id}/explain` | 200 `{run_id, score}` (`score` as above, with `explanation`). The LLM explains the job's current score on request and never changes it: it may cite only the score's matched/missing skills (on the right side) and only numbers from the score's facts; an invalid reply is retried or falls back. Facts sent: title, company, overall score, band, stretch, factors, skill names, uncertainty codes (no description, no salary). Stored on that score row; asking again rewrites it. Runs as agent run `job_matching`/`match_explanation` (`step.explain`, `run.completed`); audits `job.explained` (`{score_id, run_id, provider}`, no text). 409 `CONFLICT` (`job_id`) if never evaluated; 404; 503 `PROVIDER_UNAVAILABLE`/`PROVIDER_QUOTA_EXCEEDED` with a `run_id` detail, keeping the previous explanation | 015a ✅ |
| GET | `jobs/recommendations` | Paginated `JobSummary` list: open jobs (`new`, `active`) whose latest score is ≥ 60, best first. Only evaluated jobs appear; a daily report built on it is P4 | 011 ✅ |
| GET | `jobs/feeds` | Job feeds: `[{id, provider, board, company_name, enabled, last_collected_at, last_status (never\|ok\|failed), last_error (not_found\|unavailable\|malformed\|null), created_at, updated_at}]` | 016 ✅ |
| POST | `jobs/feeds` | **201**. `{provider: greenhouse\|lever, board, company_name}`: a company board on an official public read-only job-board API (Greenhouse board token from `boards.greenhouse.io/{board}`, Lever site from `jobs.lever.co/{board}`). `board` matches `^[A-Za-z0-9_-]{1,100}$` (422 otherwise). Only the board name is ever sent. 409 `CONFLICT` (`body.board`) if added already. Audits `job_feed.created` | 016 ✅ |
| PATCH | `jobs/feeds/{id}` | `company_name`, `enabled`. 404 | 016 ✅ |
| DELETE | `jobs/feeds/{id}` | **204**. Its jobs stay; nothing refreshes them, so they are archived after 30 days. 404 | 016 ✅ |
| POST | `jobs/refresh` | **202** `{run_id}`; collection runs in the background over the enabled feeds. Postings are deduplicated against every job (normalised URL, then company + title + description) and record a `{provider}:{board}` source. After a feed succeeds, its open (`new`/`active`) jobs it no longer lists, and no other feed lists, become `expired`; an expired job listed again becomes `active`. Open jobs whose feed sources no feed has listed for 30 days become `archived`. Manual-only and applied jobs are never changed. A failing feed is recorded and does not stop the others; its jobs are not expired. 409 `CONFLICT` if no feed is enabled or a run is in progress (a run still running after 30 minutes is marked `failed`). Audits `jobs.refresh_started`, `jobs.refresh_finished` (status and counts) | 016 ✅ |
| GET | `jobs/collection-runs/{id}` | `{id, status (running\|completed\|partial\|failed), started_at, completed_at, feed_results [{feed_id, provider, board, status (ok\|failed), error, fetched, created, seen}], expired, archived}`. 404 | 016 ✅ |
| GET | `jobs/market-insights` | Deterministic, no LLM, over open jobs: `{open_jobs, new_last_7_days, top_skills, top_locations, top_companies, by_source}`, each list `[{name, jobs}]`, top 10, most first. Skills are the vocabulary skills the descriptions mention; `by_source` is `manual` or the feed provider | 016 ✅ |

## applications
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `applications` | Paginated. Filters `status`, `company` (substring), `follow_up_due=true` (`next_follow_up` ≤ today, open statuses only). `sort` one of `updated_at`, `application_date`, `next_follow_up`, `role`, `-` for descending, default `-updated_at`; nulls last | 007 ✅ |
| POST | `applications` | **201**. Either `job_id` (company from the job; `role` defaults to the job title) or `company_name` + `role` (company matched by name like job import). Optional `status` (default `planned`), `application_date` (not in the future; today if omitted and the status means sent), `next_follow_up`, `resume_version` (≤ 100), `notes` (≤ 5,000). 404 unknown job; 409 `CONFLICT` if the job already has an application | 007 ✅ |
| GET | `applications/{id}` | `{id, job_id, company {id, name, website, industry}, role, status, allowed_statuses[], application_date, next_follow_up, resume_version, notes, created_at, updated_at}`; 404 | 007 ✅ |
| PATCH | `applications/{id}` | Partial: only sent fields change; null clears optional fields; `role`/`status` cannot be null; job and company are fixed. A `status` not in `allowed_statuses` → **409 `CONFLICT`** with `details[{field: "body.status", message}]`, and nothing changes | 007 ✅ |
| DELETE | `applications/{id}` | Hard delete; `data: null`. A linked job in `applied` becomes `active`. **Its interviews are deleted with it** (010b) | 007 ✅ |

An application is recorded, never submitted by the API.

**Status lifecycle:**

| From | To |
|---|---|
| `planned` | `applied`, `withdrawn` |
| `applied` | `screening`, `interview`, `offer`, `rejected`, `withdrawn` |
| `screening` | `interview`, `offer`, `rejected`, `withdrawn` |
| `interview` | `offer`, `rejected`, `withdrawn` |
| `offer` | `accepted`, `rejected`, `withdrawn` |
| `accepted`, `rejected`, `withdrawn` | none (final) |

- Setting the current status again is a no-op.
- "Sent" statuses (all but `planned` and `withdrawn`) default `application_date` to today and
  move a linked job to `applied`.
- Audit events: `application.created`, `application.status_changed` (`{from, to}`),
  `application.updated` (`{fields}`), `application.deleted`. Role and notes are never
  recorded.

## recruiters
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `recruiters` | Paginated: `[{id, name, company {id, name, website, industry} \| null, email, phone, notes, last_contacted_at, created_at, updated_at}]`. Filters `q` (name substring), `company` (substring; `%` and `_` literal). `sort` one of `name`, `last_contacted_at`, `updated_at`, `-` for descending, default `-last_contacted_at`; never-contacted last | 008 ✅ |
| POST | `recruiters` | **201**. Required `name` (≤ 200); optional `company_name` (shared company, matched like job import), `email` (≤ 254, `name@domain.tld` shape), `phone` (6–15 digits; `+ ( ) - .` and spaces allowed), `notes` (≤ 5,000). Contact details stay local; validation errors never echo them | 008 ✅ |
| PATCH | `recruiters/{id}` | Partial; null clears an optional field and `company_name: null` unlinks; `name` cannot be null; 404 | 008 ✅ |
| POST | `recruiters/{id}/interactions` | **201**. `interaction_type` `email\|call\|message\|meeting\|other`; optional `message` (1–10,000), `interaction_date` (offset required, returned UTC; default now; at most 5 min in the future), `next_follow_up` (date). Moves `last_contacted_at` forward only. 404 | 008 ✅ |
| GET | `recruiters/{id}/interactions` | Paginated, newest `interaction_date` first: `[{id, recruiter_id, interaction_type, message, interaction_date, next_follow_up, created_at}]`; 404 | 008 ✅ |
| POST | `recruiters/{id}/interactions/{interaction_id}/actions/confirm` | Since 015e every interaction also returns `extracted_actions [{type: send_resume\|schedule_call\|share_details\|apply\|follow_up, due_date, evidence}]` and `confirmation_status` (`none\|pending\|confirmed\|dismissed`). Actions are found by **local rules** when the interaction is logged (never an LLM: the message is a private conversation); due dates are read relative to the interaction's date (today/EOD, tomorrow, weekday, next week, `20 Dec`). Confirm → `confirmed`, and if `next_follow_up` is empty it becomes the earliest due date. Nothing contacts the recruiter. 409 unless `pending` (`details[0].message` = status); 404 (also for another recruiter's interaction) | 015e ✅ |
| POST | `recruiters/{id}/interactions/{interaction_id}/actions/dismiss` | → `dismissed`; nothing else changes. 409 unless `pending`; 404 | 015e ✅ |

Nothing here messages a recruiter. Audit events: `recruiter.created`, `recruiter.updated`
(`{fields}`), `recruiter.interaction_added` (`{interaction_type}`), `recruiter.actions_extracted` (`{count, types}`), `recruiter.actions_confirmed`/`actions_dismissed` (`{interaction_id}`); never names, contact
details, notes or messages.

## skills
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `skills` | Paginated: `[{id, name, category, proficiency, verification_status, evidence_count, last_assessed_at, created_at, updated_at}]`. Filters `q` (name substring; `%`/`_` literal), `category` (exact, case-insensitive), `verification_status`. `sort` one of `name`, `updated_at`, `evidence_count`, `-` for descending, default `name` | 009 ✅ |
| POST | `skills` | **201**. `name` (≤ 100; unique ignoring case and spacing, else 409 `CONFLICT`), optional `category` (≤ 50), `proficiency` `beginner\|intermediate\|advanced\|expert`. Starts `unverified` | 009 ✅ |
| PATCH | `skills/{id}` | Partial. On a **verified** skill, a real change to `name` or `proficiency` → **409 `APPROVAL_REQUIRED`** (`details` name the field), nothing changes and `skill.change_blocked` is audited; `category` and unchanged values are fine. Since 012 the refusal also creates (or reuses) a pending `verified_skill` recommendation, named by a second detail `{field: "recommendation_id", message: <id>}`; approving it applies the change. `verification_status` is not patchable (422). 404 | 009 ✅, 012 ✅ |
| GET | `skills/gaps` | Market skill gaps | 011 |
| POST | `skills/{id}/verify` | **201**. Evidence `{source_type: certificate\|project\|work_experience\|assessment\|publication\|other, source_reference? (≤ 500), evidence_description (1–2,000)}`; marks the skill `verified`. Returns the skill with `evidence[{id, source_type, source_reference, evidence_description, verified_at}]`. More evidence on a verified skill is allowed. 404 | 009 ✅ |

## learning
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `learning/roadmap` | The current (newest) roadmap: `{id, items[{skill, activity, reason, estimated_hours, adopted_activity_id}], gaps[{skill, jobs}], agent_run_id, created_at}`; items in learning order, positions 1-based. 404 until one is generated | 015b ✅ |
| POST | `learning/roadmap/generate` | **201**, same shape. Gaps are deterministic: skills the current scores of open (`new`/`active`) jobs list as missing, minus skills you have now (by canonical key), most demanded first, top 10. The LLM plans 1–8 items from them plus target roles, sanitized career goals and approved goal memories; an item for a skill that is not a gap is rejected (retry/fallback). Runs as agent run `learning`/`roadmap` (`step.plan`, `run.completed`); audits `learning.roadmap_generated` (`{run_id, items, gaps}`). 409 with no gaps (no LLM call); 503 with a `run_id` detail keeps the previous roadmap | 015b ✅ |
| POST | `learning/roadmap/{roadmap_id}/items/{position}/adopt` | **201** `{roadmap, activity}`: creates a `planned` learning activity from the item (title = `activity`; linked to your skill of the same name if you have one) and records its id on the item, in one transaction. 409 if the roadmap is not current (`roadmap_id`) or the item was adopted (`details[0].message` = activity id); 404 unknown roadmap or position; 422 position < 1. Audits `learning.activity_added` and `learning.roadmap_item_adopted` (`{position, activity_id}`) | 015b ✅ |
| GET | `learning/activities` | Paginated: `[{id, activity, skill {id, name, verification_status} \| null, status, hours_spent, evidence, completed_at, created_at, updated_at}]`. Filters `status`, `skill_id`. `sort` one of `updated_at`, `activity`, `hours_spent`, `completed_at`, `-` for descending, default `-updated_at`; nulls last | 010a ✅ |
| POST | `learning/activities` | **201**. `activity` (1–200), optional `skill_id` (404 if unknown), `status` `planned\|in_progress\|completed\|dropped` (default `planned`), `hours_spent` (0–10,000, one decimal; default 0), `evidence` (≤ 2,000), `completed_at` (only with `completed`; offset required; not in the future; default now) | 010a ✅ |
| PATCH | `learning/activities/{id}` | Partial progress update; `hours_spent` is the new total. Status moves freely; `completed_at` is set on entering `completed` (now unless given), kept on re-sends, cleared on leaving it. `activity`, `status`, `hours_spent`, `completed_at` cannot be null. 404 | 010a ✅ |

Audit events: `learning.activity_added`, `learning.status_changed` (`{from, to}`),
`learning.activity_updated` (`{fields}`); titles and evidence are never recorded.

## interviews
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `interviews` | Paginated: `[{id, application {id, role, status, company}, round, interview_type, scheduled_at, feedback, strengths[], weaknesses[], next_actions[], created_at, updated_at}]`. Filters `application_id`, `interview_type`, `upcoming=true` (scheduled now or later). `sort` one of `scheduled_at`, `round`, `updated_at`, `-` for descending, default `scheduled_at` (soonest first); unscheduled last | 010b ✅ |
| POST | `interviews` | **201**. `application_id` (404 if unknown), `round` 1–20 (unique per application, else 409 `CONFLICT` on `body.round`), `interview_type` `phone_screen\|technical\|system_design\|behavioral\|hr\|managerial\|take_home\|other`, optional `scheduled_at` (offset required), `feedback` (≤ 5,000), `strengths`/`weaknesses`/`next_actions` (≤ 20 items of ≤ 200, trimmed, de-duplicated). The application's status does **not** change | 010b ✅ |
| GET | `interviews/{id}` | Details, same shape. 404 | 010b ✅ |
| PATCH | `interviews/{id}` | Partial; the application is fixed. `scheduled_at: null` unschedules; `round`, `interview_type` and the lists cannot be null. Round clash → 409. 404 | 010b ✅ |
| POST | `interviews/{id}/prepare` | **201** `{id, interview_id, focus_areas[{topic, reason, skill\|null}], questions[{question, kind: technical\|behavioral\|situational\|company\|other, tips}], questions_to_ask[], agent_run_id, created_at}`. Sent to the LLM: interview type and round, role, company, your skill names (with verified flag) and target roles, and the linked job's title, description (first 4,000 characters, sanitized) and current matched/missing skills. Never feedback, strengths, weaknesses, next actions or application notes. A focus area's `skill` must be one of those skills (else the reply is invalid: retry/fallback). Stored; newest is current. Agent run `interview`/`preparation` (`step.prepare`, `run.completed`); audits `interview.prepared` (`{preparation_id, run_id}`). 404; 503 with `run_id` keeps the previous one | 015c ✅ |
| GET | `interviews/{id}/preparation` | The newest preparation, same shape. 404 for an unknown interview or none yet | 015c ✅ |

Audit events: `interview.created` (`{interview_type, round}`), `interview.updated`
(`{fields}`); feedback and the lists may name interviewers and are never recorded.

## assistant
| Method | Path | Notes | Task |
|---|---|---|---|
| POST | `assistant/chat` | `{message (1–4000, trimmed), conversation_id?}` (omit to start one; unknown → 404). Runs the `assistant_chat` workflow: deterministic intent → sanitized context sections → validated LLM answer. 200 `{conversation_id, run_id, intent, sources[], message: {id, role, content, agent_run_id, created_at}, pending_approvals[]}`; since 014b a first-person message is also scanned for durable facts (LLM, each must quote the message); each becomes a pending memory with a `career_memory` approval draft, `pending_approvals` lists the drafts and the run ends `awaiting_approval`. Extraction failures never fail the chat; `sources` are context sections the answer cites (only sections actually sent; anything else is rejected and retried). Only the sanitized current question and context leave the machine: no history, salaries, recruiters or contact details. Provider failure → 503 `PROVIDER_UNAVAILABLE`/`PROVIDER_QUOTA_EXCEEDED` with a `run_id` detail; the question and the failed run are kept | 014a ✅ |
| GET | `assistant/conversations` | Paginated, most recently active first: `[{id, title (first 80 chars of the first message), message_count, created_at, updated_at}]` | 014a ✅ |
| GET | `assistant/conversations/{id}` | `{id, title, created_at, updated_at, messages: [...]}` oldest first. 404 | 014a ✅ |
| GET | `assistant/runs/{id}` | `{id, conversation_id, agent_name, workflow_name, provider, model, prompt_version, status: running\|completed\|failed\|awaiting_approval, intent, confidence (null), started_at, completed_at, error_summary (error code), resumed_from_run_id (014b), audit_logs: [{event_type, sanitized_input_reference, sanitized_output_reference, sources, validation_result, metadata, timestamp}]}`. Audit rows hold references (`conversation_messages:{id}`), never text. 404 | 014a ✅ |
| GET | `assistant/memory` | Paginated, most recently updated first; filters `status` (`pending|active|rejected|archived|expired`), `kind` (`goal|preference|constraint|fact`). `[{id, kind, content, status, version, source_run_id, source_message_id, pending_recommendation_id, created_at, updated_at}]`. Pending memories whose draft expired or was superseded turn `expired`. Only `active` memories are assistant context (section `memory`) | 014b ✅ |
| PATCH | `assistant/memory/{id}` | `{kind?, content? (1–300), status?: active\|archived}`. Only active or archived memories (else 409, `details[0].message` = status). A real `kind`/`content` change is material: nothing changes (not even `status` in the same request), `memory.change_blocked` is audited, an approval draft is created or reused and 409 `APPROVAL_REQUIRED` names it (`recommendation_id`). `status` alone applies (`memory.updated`). 404 | 014b ✅ |

## notifications
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `notifications` | Paginated, newest first (`created_at` desc, then id; no `sort`): `[{id, notification_type, title, message, priority, channel, entity_type, entity_id, read_at, created_at}]`. Filters `read` (true/false), `priority` `low\|normal\|high`, `notification_type` `follow_up_due\|interview_upcoming\|naukri_action_required` (019) | 010c ✅ |
| PATCH | `notifications/{id}/read` | Sets `read_at` once; a retry keeps the first time. Returns the notification. 404 | 010c ✅ |
| POST | `notifications/read-all` | Marks every unread notification read; `data: {updated}` | 010c ✅ |

There is no create endpoint: the system creates notifications. The reminder job
(`uv run python -m app.cli send-reminders`, scheduled daily at 09:30 and at logon by task 020) adds:
- `follow_up_due` (priority `normal`): open applications whose `next_follow_up` is today or
  earlier.
- `interview_upcoming` (priority `high`): interviews in the next 24 hours.

Each has an idempotency key, so reruns add nothing until the date moves. A run is audited as
`notifications.generated` (`{follow_up_due, interview_upcoming}` counts). Reading isn't
audited. Reminder text names the company and role; it stays local (Telegram delivery, 017,
must sanitize).

## telegram
Configured only in `.env`: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `TELEGRAM_USER_ID` (all
three, else "not configured"). Official Bot API (`sendMessage`, `getUpdates` polling; no
webhook, since the app has no public URL). CLI: `uv run python -m app.cli telegram-deliver`,
`telegram-poll` (scheduled in task 020).

| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `telegram/status` | `{configured, last_polled_at, last_delivered_at}`. Never returns the token or ids | 017 ✅ |
| POST | `telegram/deliver` | `{sent, notifications}`. One message with **counts only** (`Career reminders: 2 follow-ups due, 1 interview in the next 24 hours.` plus the number of pending approvals) for unread notifications of the last 7 days not sent before (`notifications.telegram_sent_at`). No company, role or recruiter text. Nothing to send → `sent: false`, no message. 409 `CONFLICT` if not configured; 502 `INTEGRATION_ERROR` (`details[0] {field: telegram, message: kind}`; reminders stay unsent). Audits `telegram.delivered` (`{notifications}`) | 017 ✅ |
| POST | `telegram/poll` | `{received, accepted, ignored}`. Reads new updates once each (stored offset, committed before a command runs). **Sender verification**: acted on only if the chat id and sender id are the configured ones, the message is not forwarded and was sent in the last 10 minutes (1 minute of clock skew allowed); everything else is `ignored`. Commands: `/pending` (pending profile recommendations, up to 20: 8-character reference, section, and for `headline`/`key_skills`/`verified_skill` the suggestion through `sanitize_text`, first 200 characters; `career_memory` content is never sent), `/approve <ref>`, `/reject <ref>` (same rules as the API, `decided_by: telegram`; a Naukri section only joins the update queue), `/help`; anything else gets the help. 409 if not configured; 502 on a Telegram failure (a decision already made stands). Audits `telegram.polled` (`{received, accepted, ignored, commands}`) | 017 ✅ |

## sync
| Method | Path | Notes | Task |
|---|---|---|---|
| POST | `sync/github/push` | `{pushed, unchanged, conflicts, failed}`. Writes `sync/profile.json` (`build_snapshot_content`: no salary), `sync/skills.json` (`name, category, proficiency, verification_status`; no evidence) and `sync/update_queue.json` (approved Naukri updates in `approved`/`queued`: `id, section, approved_content, status, queued_at`), every string through `sanitize_text`, JSON with sorted keys. Each write is a sync event keyed `push:{path}:{sha256}`, so unchanged content is not pushed again. A file is only replaced if its GitHub sha is the one this app last wrote; otherwise the push is a `conflict` event (`conflict_data {path, remote_sha}`) and the file waits for a resolution. A failing file is a `failed` event (`{error: kind}`), retried next push. 502 `INTEGRATION_ERROR` (`github`, kind) if no file could be written; 409 if not configured. Audits `sync.pushed` (counts) | 018 ✅ |
| POST | `sync/github/pull` | `{applied, skipped, failed}`. Reads `sync/inbox/decisions.json` `{decisions: [{recommendation_id, decision: approved\|rejected}]}` (≤ 500) and applies each once (`pull:{recommendation_id}:{decision}`) through the approval service, `decided_by: github`; one that cannot apply is a `failed` event with the error code (`NOT_FOUND`, `CONFLICT`). No file → all zero. A file that is not valid JSON or does not match the schema → 502 `malformed`, nothing applied. 409 if not configured. Audits `sync.pulled` (counts) | 018 ✅ |
| GET | `sync/status` | `{configured, repo, branch, last_push_at, last_pull_at, events: {sync_status: count}}`. Never the token | 018 ✅ |
| GET | `sync/queue` | Paginated sync events needing attention (`pending`, `conflict`, `failed`), newest first: `[{id, entity_type, entity_id, operation (push\|pull), idempotency_key, sync_status, conflict_data, created_at, synchronized_at}]` | 018 ✅ |
| POST | `sync/resolve-conflict` | `{event_id, resolution: keep_local\|keep_remote}` → the event, `synced`, `conflict_data.resolution` set. `keep_local` overwrites the GitHub file with the current local record (502 on failure); `keep_remote` keeps GitHub's file as the baseline and the next local change overwrites it. 404; 409 `CONFLICT` if not a conflict; 422. Audits `sync.conflict_resolved` (`{path, resolution}`) | 018 ✅ |

Configuration: `.env` `GITHUB_SYNC_REPO` (`owner/name`, a private repository the user owns),
`GITHUB_SYNC_BRANCH` (default `main`), `GITHUB_TOKEN_CREDENTIAL` (default
`ai-career-platform/github`): the token is read from Windows Credential Manager at startup
(`cmdkey /generic:ai-career-platform/github /user:token /pass:<fine-grained token with
Contents read/write on that repository>`). CLI: `uv run python -m app.cli github-sync` (push,
then pull; scheduled in task 020). Hosted (022): `GITHUB_SYNC_TOKEN` replaces Credential
Manager.

## scheduled-jobs
| Method | Path | Notes | Task |
|---|---|---|---|
| POST | `scheduled-jobs/{job}/run` | **Machine token, not the user's JWT**: header `X-Job-Token` = `JOB_TRIGGER_TOKEN`. `job` one of `send-reminders`, `collect-jobs`, `telegram-deliver`, `telegram-poll`, `github-sync`, `backup` (else 422). Runs the job to completion through the same runner as the CLI → `{job, summary}`, audited `job.completed {job, duration_ms}`. A failing job → 500 `JOB_FAILED`, `details [{field: <job>, message: <the job's error code>}]`, audited `job.failed`. Missing or wrong token → 401 `NOT_AUTHENTICATED`; `JOB_TRIGGER_TOKEN` not set → 403 `JOB_TRIGGER_DISABLED`. Every job is idempotent; called by `.github/workflows/scheduled-jobs.yml` | 022 ✅ |

## settings and health
| Method | Path | Notes | Task |
|---|---|---|---|
| GET | `health` | public; 200 `data: {status: "ok", database: "ok"}` after `SELECT 1`. Database unreachable → 503 `DATABASE_UNAVAILABLE`, details `[{field: "database", message: "unreachable"}]`, cause only in the log | 001 ✅, 002 ✅ |
| GET | `settings` | `{llm: {primary_provider, fallback_enabled, models: {groq, ollama}}, environment: {log_level, jwt_expires_minutes, cors_allowed_origins, llm_timeout_seconds, groq_api_key_set}, updated_at}`. The settings row is created with defaults on first read (primary `groq`, fallback on, `openai/gpt-oss-20b`, `llama3.1:8b`). Never returns a key or the database URL | 013 ✅ |
| PATCH | `settings` | Partial `{primary_provider?: groq\|ollama, fallback_enabled?, models?: {groq?, ollama?}}` (model names 1–100 chars, trimmed); unknown fields or providers → 422. Real changes audit `settings.updated` with the field names. Keys stay in `.env` | 013 ✅ |
| GET | `settings/providers` | **Live**: calls each provider's `GET /models`. `[{name, role: primary\|fallback\|disabled, model, configured, status: ok\|unreachable\|unauthorized\|not_configured\|error, model_available (null if unknown), latency_ms, checked_at}]`. Never returns keys | 013 ✅ |

## Error codes

| Code | HTTP | When |
|---|---|---|
| `VALIDATION_ERROR` | 422 | Request fails validation or a server-side input check |
| `NOT_AUTHENTICATED` | 401 | Missing, invalid, expired or revoked token |
| `INVALID_CREDENTIALS` | 401 | Wrong username or password at `auth/login` |
| `FORBIDDEN` | 403 | Action not permitted |
| `NOT_FOUND` | 404 | Object or route does not exist |
| `METHOD_NOT_ALLOWED` | 405 | Route exists but not for this method |
| `CONFLICT` | 409 | Unique constraint, invalid state transition, or sync conflict |
| `RATE_LIMITED` | 429 | Sensitive endpoint rate limit; `Retry-After` set |
| `APPROVAL_REQUIRED` | 409 | A sensitive action was attempted without an approval. Used from task 009: material changes to a verified skill; since 012 `details` also carry `recommendation_id`, the approval draft |
| `PROVIDER_UNAVAILABLE` | 503 | Every allowed LLM provider failed after its retry and the fallback (task 013; raised by `llm_service`, used by the agents from 014) |
| `PROVIDER_QUOTA_EXCEEDED` | 503 | A provider returned 429 (free-tier rate limit or quota); the call stops, `details[0]` names the provider. Never falls back to paid usage (task 013) |
| `INTEGRATION_ERROR` | 502 | Telegram (017) or GitHub (018) failure; `details[0]` `{field: integration, message: kind}` (Telegram kinds: `unauthorized`, `rate_limited`, `rejected`, `unavailable`, `malformed`). Job source failures happen in the background and are recorded on the collection run and the feed instead (016) |
| `JOB_FAILED` | 500 | A scheduled job started over HTTP failed; `details[0]` `{field: job, message: its error code}` (task 022) |
| `JOB_TRIGGER_DISABLED` | 403 | `scheduled-jobs/{job}/run` while `JOB_TRIGGER_TOKEN` is not set (task 022) |
| `DATABASE_UNAVAILABLE` | 503 | The database cannot be reached (health check; task 002) |
| `DATABASE_ERROR` | 500 | Unexpected database failure (logged with request id) |
| `INTERNAL_ERROR` | 500 | Anything unhandled (logged with request id) |

Add new codes here when they are introduced.
