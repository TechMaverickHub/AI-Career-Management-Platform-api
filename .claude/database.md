# AI Career Management Platform API — Database Schema

SQLite, managed **only** through SQLAlchemy 2.0 models and Alembic migrations. Raw SQL appears
only inside migrations (pragmas, indexes, batch rewrites).

> Status: migrations `0001_baseline` (task 002), `0002_auth` (task 003),
> `0003_career_profile` (task 004) and `0004_audit_events` (task 005). Tables marked ✅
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
  `source` CHECK `manual|import` (`naukri` in task 019 and `optimizer` in task 012 extend it),
  `captured_at`. Written only when the sanitized content differs from the latest snapshot.

### audit (task 005, extended in 014)
- **audit_events** (✅ migration `0004_audit_events`): `id`, `event_type VARCHAR(64)`,
  `entity_type`, `entity_id` (internal UUID), `summary VARCHAR(300)` (a fixed sentence from
  code), `metadata JSON` (ids, versions, sources only; ORM attribute `event_metadata`),
  `created_at` (indexed). Written in the same transaction as the change it describes.
  Feeds `dashboard/activity` and the overview.

### jobs (tasks 006, 011)
- **companies**: `id`, `name unique`, `website`, `industry`,
  `credibility_status (unknown|verified|suspicious)`, `watchlist_status`, `notes`.
- **jobs**: `id`, `company_id FK`, `title`, `description`, `location`, `experience_min`,
  `experience_max`, `salary_min`, `salary_max`, `salary_type`, `job_url`, `employment_type`,
  `status (new|active|applied|archived|expired|manual_review)`, `published_at`, `collected_at`,
  `expires_at`. Indexes `(status, collected_at)`, `company_id`.
- **job_sources**: `id`, `job_id FK CASCADE`, `source_name`, `source_url`, `first_seen_at`,
  `last_seen_at`. Unique `(source_name, source_url)`; basis for deduplication.
- **job_match_scores**: `id`, `job_id FK CASCADE`, `overall_score`, `technical_fit`,
  `experience_fit`, `role_relevance`, `location_fit`, `salary_fit`, `company_quality`,
  `matched_skills JSON`, `missing_skills JSON`, `uncertainty JSON`, `explanation`,
  `scoring_model_version`, `evaluated_at`.

### applications (task 007)
- **applications**: `id`, `job_id FK null`, `company_id FK`, `role`, `application_date`,
  `status (planned|applied|screening|interview|offer|rejected|withdrawn)`, `match_score`,
  `resume_version`, `next_follow_up`, `notes`. Index `(status, next_follow_up)`.

### recruiters (task 008)
- **recruiters**: `id`, `name`, `company`, `email`, `phone`, `notes`. Contact fields stay local.
- **recruiter_interactions**: `id`, `recruiter_id FK CASCADE`, `interaction_type`, `message`,
  `interaction_date`, `extracted_actions JSON`, `confirmation_status`, `next_follow_up`.

### skills (task 009)
- **skills**: `id`, `name unique`, `category`,
  `verification_status (unverified|pending|verified)`, `proficiency`, `last_assessed_at`.
- **skill_evidence**: `id`, `skill_id FK CASCADE`, `source_type`, `source_reference`,
  `evidence_description`, `verified_at`.

### learning, interviews, notifications (task 010)
- **learning_activities**: `id`, `skill_id FK null`, `activity`, `status`, `hours_spent`,
  `evidence`, `completed_at`.
- **interviews**: `id`, `application_id FK`, `round`, `scheduled_at`, `interview_type`,
  `feedback`, `strengths JSON`, `weaknesses JSON`, `next_actions JSON`.
- **notifications**: `id`, `notification_type`, `title`, `message`, `priority`,
  `channel (in_app|telegram)`, `read_at`, `created_at`. Idempotency key unique per
  scheduled notification.

### profile optimizer (tasks 012, 019)
- **profile_recommendations**: `id`, `section`, `original_content`, `suggested_content`,
  `reason`, `supporting_evidence JSON`, `confidence`, `status`, `prompt_version`, `created_at`,
  `expires_at`.
- **profile_approvals**: `id`, `recommendation_id FK`, `decision (approved|rejected|edited)`,
  `edited_content`, `approved_at`, `decided_by (api|telegram)`.
- **profile_update_queue**: `id`, `recommendation_id FK`, `idempotency_key unique`,
  `approved_content`, `status` (the Naukri state machine in [architecture.md](architecture.md)),
  `created_at`, `processed_at`, `failure_reason`. At most one item per day reaches `QUEUED`.

### agents (tasks 014–015)
- **agent_runs**: `id`, `agent_name`, `workflow_name`, `provider`, `model`, `prompt_version`,
  `status`, `confidence`, `started_at`, `completed_at`, `error_summary`.
- **agent_audit_logs**: `id`, `agent_run_id FK`, `event_type`, `sanitized_input_reference`,
  `sanitized_output_reference`, `sources JSON`, `validation_result JSON`, `metadata JSON`,
  `timestamp`. References, not full prompts or answers.
- Conversations and memory tables are designed in task 014.

### synchronisation (task 018)
- **sync_events**: `id`, `entity_type`, `entity_id`, `operation`, `idempotency_key unique`,
  `sync_status (pending|synced|conflict|failed)`, `conflict_data JSON`, `created_at`,
  `synchronized_at`.

## Migration discipline

- One Alembic revision per model change, committed with the change.
- `uv run alembic upgrade head` must work on an empty database file.
- `uv run alembic check` must report no pending changes before handover.
- Back up `data/*.db` before applying migrations to real data (task 020 automates this).
