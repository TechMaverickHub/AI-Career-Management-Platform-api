# AI Career Management Platform API — Database Schema

SQLite locally, Postgres (Neon) when hosted (task 022): the same models and migrations serve
both, with no schema change. Managed **only** through SQLAlchemy 2.0 models and Alembic migrations. Raw SQL appears
only inside migrations (pragmas, indexes, batch rewrites).

> Status: migrations `0001_baseline` (task 002), `0002_auth` (task 003),
> `0003_career_profile` (task 004), `0004_audit_events` (task 005), `0005_jobs` (task 006)
> `0006_applications` (task 007), `0007_recruiters` (task 008), `0008_skills` (task 009),
> `0009_learning_activities` (task 010a), `0017_learning_roadmaps` (task 015b), `0010_interviews` (task 010b), `0018_interview_preparations` (task 015c),
> `0011_notifications` (task 010c) and `0012_job_match_scores` (task 011). Tables marked ✅
> exist; the rest list the task that will create them. Update this file when a migration lands.

## Conventions

- **PKs:** UUID4 strings (`VARCHAR(36)`), generated in Python: `id: Mapped[UUIDPk]`.
- **Timestamps:** timezone-aware UTC. `TimestampMixin` adds `created_at` (set on insert) and
  `updated_at` (set on insert and update), both from Python. SQLite drops `tzinfo`, so a
  custom column type re-attaches UTC on read.
- **Migrations never import app code:** `env.py` renders `UTCDateTime` as `sa.DateTime()`.
- **Enums:** `VARCHAR` with a `CHECK` constraint (SQLite has no enum type and altering a
  `CHECK` is a batch migration).
- **JSON:** flexible structured metadata (`JSON` columns); anything filtered or sorted gets a
  real column.
- **Foreign keys:** enforced with `PRAGMA foreign_keys=ON` on every connection. Deletes are
  `RESTRICT` unless stated; children that cannot exist alone cascade.
- **Connection pragmas:** `foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout`.
- **Migrations:** `render_as_batch=True`, naming convention for constraints so batch
  operations can drop them. Revision ids are sequential (`--rev-id 0002`).
- **Migrations run with foreign keys off** (`create_db_engine(..., enforce_foreign_keys=False)`):
  a batch migration drops and recreates a table, and with enforcement on, dropping a parent
  would cascade-delete child rows. `env.py` runs `PRAGMA foreign_key_check` before committing
  and fails the migration on any violation.
- **Timestamps:** `Mapped[datetime]` maps to `UTCDateTime` automatically
  (`Base.type_annotation_map`); naive datetimes are rejected on write.
- **Sensitive columns** (`current_salary`, `expected_salary`, recruiter contact fields) are
  never included in sanitized snapshots, AI input or GitHub records.

## Tables

### auth (task 003 ✅, migration `0002_auth`)
- **users**: `id`, `username VARCHAR(50)` unique, CHECK `username = lower(username)`,
  `password_hash (argon2id)`, `token_version INT DEFAULT 0` (incremented on password change;
  tokens carrying an older version are rejected), `created_at`, `updated_at`. One row: the
  CLI refuses a second user.
- **revoked_tokens**: `jti PK`, `expires_at` (indexed), `revoked_at`. Written on logout; rows
  past `expires_at` are purged on each logout.

### career profile (task 004 ✅, migration `0003_career_profile`)
- **career_profiles**: `id`, `target_roles JSON list`, `experience_years REAL` (CHECK 0–60 or
  null), `preferred_locations JSON list`, `preferred_company_types JSON list`,
  `current_salary INT`, `expected_salary INT` (whole ₹/year, private), `career_goals TEXT`
  (original text), `created_at`, `updated_at`. One row (single user), created on first read.
- **profile_snapshots**: `id`, `profile_version INT` unique, `sanitized_content JSON`
  (roles, experience, locations, company types, sanitized goals; no salaries),
  `source` CHECK `manual|import` (`naukri` in task 019 extends it; `optimizer` waits until a recommendation changes the career profile, which none in 012 does),
  `captured_at`. Written only when the sanitized content differs from the latest snapshot.

### settings (task 013 ✅, migration 0014)
- **app_settings**: one row, created with defaults on first read. `id`, `llm_primary_provider`
  CHECK `groq|ollama`, `llm_fallback_enabled` BOOL, `llm_models JSON` (`{groq, ollama}` model
  names), `created_at`, `updated_at`. Secrets (`GROQ_API_KEY`) stay in `.env`, never here.

### audit (task 005, extended in 014)
- **audit_events** (✅ migration `0004_audit_events`): `id`, `event_type VARCHAR(64)`,
  `entity_type`, `entity_id` (internal UUID), `summary VARCHAR(300)` (a fixed sentence from
  code), `metadata JSON` (ids, versions, sources only; ORM attribute `event_metadata`),
  `created_at` (indexed). Written in the same transaction as the change it describes.
  Feeds `dashboard/activity` and the overview.

### jobs (task 006 ✅, migration `0005_jobs`; scores: task 011 ✅)
- **companies**: `id`, `name VARCHAR(200)` (first spelling seen), `name_key` unique
  (case-folded, whitespace collapsed; the match key), `website`, `industry`,
  `credibility_status` CHECK `unknown|verified|suspicious` (default `unknown`),
  `watchlist_status` CHECK `none|watching|excluded` (default `none`), `notes`, `created_at`,
  `updated_at`. Created by job import; a later import fills an empty website or industry and
  never overwrites one.
- **jobs**: `id`, `company_id FK` (indexed), `title`, `description TEXT`, `location`,
  `experience_min/max REAL`, `salary_min/max INT` (whole ₹), `salary_type` CHECK
  `annual|monthly`, `job_url` (as given), `employment_type` CHECK
  `full_time|part_time|contract|internship|temporary`, `status` CHECK
  `new|active|applied|archived|expired|manual_review` (default `new`), `fingerprint
  VARCHAR(64)` unique (SHA-256 of company key, title and description, normalised),
  `published_at`, `collected_at`, `expires_at`, `created_at`, `updated_at`. CHECKs min ≤ max
  for experience and salary. Index `(status, collected_at)`.
- **job_sources**: `id`, `job_id FK CASCADE` (indexed), `source_name` (`manual`, or
  `{provider}:{board}` for a feed, task 016),
  `source_url` (normalised URL, indexed; null for a pasted JD without a link),
  `first_seen_at`, `last_seen_at`. Unique `(source_name, source_url)`. A URL seen by any
  source identifies the job.
- **job_match_scores** (task 011 ✅, migration `0012_job_match_scores`):
  - `id`, `job_id FK CASCADE` (indexed)
  - `overall_score` and the six factors `technical_fit`, `experience_fit`, `role_relevance`,
    `location_fit`, `salary_fit`, `company_quality`: INT, each CHECK 0–100
  - `is_stretch BOOLEAN`
  - `matched_skills JSON`, `missing_skills JSON` (skill names)
  - `uncertainty JSON` (`[{factor, reason}]`)
  - `explanation TEXT` (null until `POST jobs/{id}/explain`, task 015a; never changes the score)
  - `scoring_model_version VARCHAR(20)`, `evaluated_at` (indexed)

  Each evaluation is a new row; the newest per job is its current score. No salary amount is
  stored, only `salary_fit`.
- **job_feeds** (task 016 ✅, migration `0020_job_feeds`): `id`, `provider` CHECK
  `greenhouse|lever`, `board VARCHAR(100)`, `company_name`, `enabled BOOLEAN` (default true),
  `last_collected_at`, `last_status` CHECK `never|ok|failed` (default `never`), `last_error`
  (a source error kind), `created_at`, `updated_at`. Unique `(provider, board)`.
- **job_collection_runs** (task 016 ✅, migration `0020_job_feeds`): `id`, `status` CHECK
  `running|completed|partial|failed` (default `running`), `started_at` (indexed),
  `completed_at`, `feed_results JSON` (per feed: status, error kind, counts), `expired INT`,
  `archived INT`. No posting text is stored here.

### applications (task 007 ✅, migration `0006_applications`)
- **applications**: `id`, `job_id FK` (nullable, **unique**: one application per job),
  `company_id FK` (indexed), `role VARCHAR(200)`, `status` CHECK
  `planned|applied|screening|interview|offer|accepted|rejected|withdrawn` (default
  `planned`; lifecycle in [api-spec.md](api-spec.md)), `application_date DATE`,
  `next_follow_up DATE`, `resume_version VARCHAR(100)`, `notes TEXT` (local only),
  `created_at`, `updated_at`. Index `(status, next_follow_up)`. No `match_score` column: the
  score belongs to the job (`job_match_scores`). Showing it on applications is a follow-up
  from task 011.

### recruiters (task 008 ✅, migration `0007_recruiters`)
- **recruiters**: `id`, `name VARCHAR(200)`, `company_id FK` (nullable, indexed; the shared
  `companies` row), `email VARCHAR(254)`, `phone VARCHAR(30)`, `notes TEXT`,
  `last_contacted_at` (indexed; the latest interaction date, only moves forward),
  `created_at`, `updated_at`. **Contact fields, notes and messages stay local:** never in
  logs, audit events, AI input or GitHub.
- **recruiter_interactions**: `id`, `recruiter_id FK CASCADE` (indexed), `interaction_type`
  CHECK `email|call|message|meeting|other`, `message TEXT`, `interaction_date`,
  `next_follow_up DATE`, `created_at`, `extracted_actions JSON` (default `[]`;
  `[{type, due_date, evidence}]`, found by local rules) and `confirmation_status` CHECK
  `none|pending|confirmed|dismissed` (default `none`), both added in 015e (migration
  `0019_recruiter_actions`).

### skills (task 009 ✅, migration `0008_skills`)
- **skills**: `id`, `name VARCHAR(100)`, `name_key` unique (case-folded, whitespace
  collapsed), `category VARCHAR(50)`, `proficiency` CHECK
  `beginner|intermediate|advanced|expert`, `verification_status` CHECK
  `unverified|verified` (default `unverified`; `pending` arrives with a review step),
  `last_assessed_at` (set on a proficiency change or new evidence), `created_at`,
  `updated_at`.
- **skill_evidence**: `id`, `skill_id FK CASCADE` (indexed), `source_type` CHECK
  `certificate|project|work_experience|assessment|publication|other`,
  `source_reference VARCHAR(500)`, `evidence_description TEXT`, `verified_at`.

### learning (task 010a ✅, migration `0009_learning_activities`)
- **learning_activities**: `id`, `skill_id FK` (nullable, indexed, `ON DELETE SET NULL`),
  `activity VARCHAR(200)`, `status` CHECK `planned|in_progress|completed|dropped` (default
  `planned`), `hours_spent REAL` (default 0, CHECK ≥ 0), `evidence TEXT`, `completed_at`
  (CHECK: set exactly when status is `completed`), `created_at`, `updated_at`.

- **learning_roadmaps** (015b, migration `0017_learning_roadmaps`): `id`, `items JSON`
  (`[{skill, activity, reason, estimated_hours, adopted_activity_id}]`), `gaps JSON`
  (`[{skill, jobs}]`, the deterministic basis), `agent_run_id FK agent_runs` SET NULL,
  `created_at` (indexed). The newest row is current; older rows are history.

### interviews (task 010b ✅, migration `0010_interviews`)
- **interviews**: `id`, `application_id FK` (required, indexed, `ON DELETE CASCADE`: an
  application's interviews go with it), `round INT` (CHECK 1–20; UNIQUE with
  `application_id`), `interview_type` CHECK
  `phone_screen|technical|system_design|behavioral|hr|managerial|take_home|other`,
  `scheduled_at` (nullable, indexed), `feedback TEXT`, `strengths JSON`, `weaknesses JSON`,
  `next_actions JSON` (lists of strings, default `[]`), `created_at`, `updated_at`.

- **interview_preparations** (015c, migration `0018_interview_preparations`): `id`,
  `interview_id FK interviews` CASCADE (indexed), `content JSON` (`{focus_areas, questions,
  questions_to_ask}`, the validated agent output), `agent_run_id FK agent_runs` SET NULL,
  `created_at` (indexed). The newest per interview is current.

### notifications (task 010c ✅, migration `0011_notifications`)
- **notifications**:
  - `id`
  - `notification_type` CHECK `follow_up_due|interview_upcoming|naukri_action_required`
    (`naukri_action_required` added in 019, migration `0023`); later producers add types in
    their own migrations
  - `title VARCHAR(200)`, `message VARCHAR(1000)`
  - `priority` CHECK `low|normal|high` (default `normal`)
  - `channel` CHECK `in_app|telegram` (default `in_app`)
  - `entity_type`, `entity_id`: what it is about, with no FK, so a notification outlives its
    subject
  - `idempotency_key VARCHAR(200)` UNIQUE, nullable (null for one-offs)
  - `telegram_sent_at` (017, migration `0021_telegram`): when a Telegram digest carried it;
    each notification is sent once
  - `read_at`, `created_at` (indexed)
- **Reminder keys:** `follow_up:{application_id}:{next_follow_up}` and
  `interview:{interview_id}:{scheduled_at, UTC to the minute}`.

### profile optimizer (task 012 ✅, migration 0013; 019 extends the queue)
- **profile_recommendations**: `id`, `section` CHECK `key_skills|headline|verified_skill|career_memory`
  (`career_memory` added in 014b, migration 0016),
  `original_content` (null; for Naukri sections the last approved content), `suggested_content`,
  `reason`, `supporting_evidence JSON`, `confidence` INT CHECK 0–100, `status` CHECK
  `pending|approved|rejected|superseded|expired`, `prompt_version` (the rule set `rules-1.0` until
  an LLM writes suggestions), `entity_type`, `entity_id` (indexed; the skill for
  `verified_skill`), `proposed_changes JSON` (`{name?, proficiency?}` for `verified_skill`),
  `created_at`, `updated_at`, `expires_at` (created or last edited + 14 days). At most one
  `pending` per section (per skill for `verified_skill`): a different suggestion supersedes it.
- **profile_approvals**: append-only decision history. `id`, `recommendation_id FK` CASCADE,
  `decision` CHECK `approved|rejected|edited`, `edited_content`, `decided_at` (documented as
  `approved_at`; renamed because it records every decision), `decided_by` CHECK `api|telegram`.
- **profile_update_queue**: `id`, `recommendation_id FK` unique, `idempotency_key` unique
  (`profile_update:{recommendation_id}`), `section` CHECK `key_skills|headline`,
  `approved_content`, `status` CHECK holding every state of the Naukri state machine in
  [architecture.md](architecture.md) in lower case, `queued_at` (indexed), `created_at`,
  `processed_at`, `failure_reason`. At most one item per local day reaches `queued`; later
  approvals wait as `approved` with `queued_at` null until `GET profile-optimizer/updates/next`
  promotes one (019). Transitions: [tasks/019-naukri-update-queue.md](tasks/019-naukri-update-queue.md).
- **profile_update_verifications** (019, migration `0023_naukri_update_verifications`): `id`,
  `update_id FK profile_update_queue` CASCADE (indexed), `screenshot_sha256 VARCHAR(64)`,
  `screenshot_ref VARCHAR(500)` (a local file name; the image never reaches the API),
  `content_matched BOOLEAN`, `captured_at`, `created_at`.

### agents (task 014a ✅, migration 0015; memory 014b ✅, migration 0016)
- **conversations**: `id`, `title` (first 80 characters of the first message), `created_at`,
  `updated_at` (latest message). Stored locally only.
- **conversation_messages**: `id`, `conversation_id FK` CASCADE, `role` CHECK `user|assistant`,
  `content TEXT` (as typed; never sent to an LLM except the current question, sanitized),
  `agent_run_id FK` SET NULL, `created_at`.
- **agent_runs**: `id`, `conversation_id FK` SET NULL (indexed), `agent_name`, `workflow_name`,
  `provider`, `model`, `prompt_version` (`{prompt_id}/{version}`), `status` CHECK
  `running|completed|failed|awaiting_approval`, `intent`, `confidence` (null until a
  deterministic basis exists), `started_at`, `completed_at`, `error_summary` (the error code),
  `resumed_from_run_id FK agent_runs` SET NULL (014b: a decision resuming a paused run).
- **career_memories** (014b): `id`, `kind` CHECK `goal|preference|constraint|fact`, `content
  TEXT` (≤ 300), `status` CHECK `pending|active|rejected|archived|expired`, `version` (+1 per
  approved change), `source_run_id FK agent_runs` SET NULL (indexed), `source_message_id FK
  conversation_messages` SET NULL, `created_at`, `updated_at`. Approval drafts live in
  `profile_recommendations` (section `career_memory`, `entity_id` = memory id,
  `proposed_changes {action: create|update, kind?, content?}`).
- **agent_audit_logs**: `id`, `agent_run_id FK` CASCADE, `step INT` (1, 2, ... per run,
  UNIQUE with `agent_run_id`; the order steps happened in, added in 022, migration `0024`,
  which numbered existing rows by timestamp then SQLite rowid), `event_type` (`run.started`,
  `node.<name>`, `run.paused`, `approvals.resolved`, `decision.applied`, `run.completed`,
  `run.failed`), `sanitized_input_reference`,
  `sanitized_output_reference` (`conversation_messages:{id}`), `sources JSON`,
  `validation_result JSON`, `metadata JSON`, `timestamp`. References, not full prompts or
  answers.

### telegram (task 017 ✅, migration `0021_telegram`)
- **telegram_state**: one row. `id`, `update_offset INT` (default 0; the next `getUpdates`
  offset, so each update is handled once), `last_polled_at`, `last_delivered_at`. No message
  text, chat or user ids are stored (the ids live in `.env`).

### synchronisation (task 018 ✅, migration `0022_sync_events`)
- **sync_events**: `id`, `entity_type` (`sync_file` for a push, `profile_recommendation` for a
  pulled decision), `entity_id VARCHAR(200)` (the path or recommendation id), `operation`
  CHECK `push|pull`, `idempotency_key VARCHAR(300)` unique (`push:{path}:{sha256}`,
  `pull:{recommendation_id}:{decision}`), `sync_status` CHECK
  `pending|synced|conflict|failed` (default `pending`, indexed), `conflict_data JSON`
  (conflict `{path, remote_sha, resolution?}`, failure `{error}`; never content),
  `created_at` (indexed), `synchronized_at`.
- **sync_state**: one row. `id`, `last_push_at`, `last_pull_at`, `written_shas JSON`
  (`{path: sha}` this app last wrote; a different remote sha is a conflict).
- `profile_approvals.decided_by` CHECK gains `github` (same migration; downgrade rewrites
  `github` decisions to `api`).

## Postgres (task 022)

- Driver `psycopg` (3); `postgres://` and `postgresql://` URLs are rewritten to
  `postgresql+psycopg://` by the settings.
- Batch migrations run as plain `ALTER` statements on Postgres; the SQLite-only
  `PRAGMA foreign_key_check` is skipped there (Postgres enforces foreign keys throughout).
- `UTCDateTime` stores naive UTC in `timestamp without time zone`, as on SQLite.
- Postgres enforces `VARCHAR` lengths and compares strings case-sensitively; the app already
  bounds lengths in its schemas and searches with `lower()`. The full suite runs on Postgres
  with `TEST_POSTGRES_URL`.
- `python -m app.cli copy-database` copies every table between any two of these databases
  (into Neon once; Neon into a local file as its backup). The SQLite `backup` job does not
  apply to Postgres.

## Migration discipline

- One Alembic revision per model change, committed with the change.
- `uv run alembic upgrade head` must work on an empty database file.
- `uv run alembic check` must report no pending changes before handover.
- Back up `data/*.db` before applying migrations to real data (task 020 automates this).
