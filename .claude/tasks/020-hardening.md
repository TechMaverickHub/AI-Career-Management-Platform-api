# 020: Hardening: offline workflows, error recovery, backup, security review, scheduling

Status: ✅ Done.

## Goal

Run the app's recurring work reliably on the user's Windows machine, including when it is
offline; keep verified backups; review security across tasks 001–019 and fix what it finds.

## Choices (user away; recommended defaults, recorded for review)

- **Scheduling: Windows Task Scheduler running CLI jobs**, not APScheduler (the decision
  architecture.md left to this task). Jobs run whether or not the API is running, survive
  reboots, catch up missed runs (`StartWhenAvailable`), and need no new package or
  in-process scheduler state. `scripts/register-scheduled-tasks.ps1` registers them; the
  user runs it (this task never changes the machine's scheduled tasks).
- **One job runner** (`app/workflows/jobs.py`): every scheduled job is an entry in a table,
  run with its own database session, timed, audited (`job.completed {job, duration_ms}` /
  `job.failed {job, code}`), exit code 0/1. The existing `send-reminders`, `telegram-*`,
  `github-sync` CLI commands move into it; new: `collect-jobs`, `backup`.
- **Schedule** (local time; 09:30 IST is the architecture's report time):

  | Job | When | Network |
  |---|---|---|
  | `send-reminders` | daily 09:30 and at logon | no |
  | `telegram-deliver` | daily 09:35 (opt-in `-Telegram`) | yes |
  | `telegram-poll` | every 5 minutes (opt-in `-Telegram`) | yes |
  | `github-sync` | every 30 minutes and at logon (opt-in `-GitHub`) | yes |
  | `collect-jobs` | Mondays 09:00 | yes |
  | `backup` | Sundays 21:00 and at logon if missed | no |

- **Backup**: SQLite online backup API (`sqlite3.Connection.backup`, consistent while the API
  runs) to `data/backups/career-YYYYMMDD-HHMMSS.db`, `PRAGMA integrity_check` on the copy
  (a bad copy is deleted and the job fails), keep the newest `BACKUP_KEEP` (8). Restore is
  a documented manual step (stop the API, copy a backup over the database): an automatic
  restore could destroy newer data.
- **Error recovery / offline**: no job retries in a loop. Every scheduled job is idempotent,
  so the next scheduled run is the retry; a failing job exits 1 with an audit entry and
  leaves nothing half-done (feeds, sync files and Telegram updates are committed per item).
- **Security review**: `.claude/security-review.md`, a checklist across the codebase with
  findings and fixes.

## Files

- `app/workflows/jobs.py`, `app/services/backup_service.py`, `app/cli.py`,
  `app/core/config.py` (`backup_dir`, `backup_keep`), `scripts/register-scheduled-tasks.ps1`,
  `.env.example`, docs.

## Edge cases

- Backup of a non-SQLite URL or a missing database file → job fails with a clear message.
- `collect-jobs` with no enabled feed or a run in progress → fails (409 message), audited.
- An unexpected exception in a job → logged (class only in the audit), exit 1.

## Checklist

- [x] Job runner and CLI
- [x] Backup service
- [x] Scheduled-task script (parse-checked with the PowerShell parser; not run)
- [x] Security review and fixes
- [x] Tests, ruff, pytest, alembic check
- [x] Live check (backup and jobs against the scratch database)
- [x] Docs and handover

## Deviations

- The CLI's `send-reminders`, `telegram-*` and `github-sync` functions (from 010c, 017, 018)
  moved into the job table (`app/workflows/jobs.py`) so every scheduled job is run, timed
  and audited the same way; their behaviour and messages are unchanged. An unconfigured
  integration is now also audited as `job.failed` (`CONFLICT`).
- Backup file names use UTC time (`career-YYYYMMDD-HHMMSS.db`), like every stored time.
- Security fix in `app/integrations/telegram/client.py` (`from None`), see
  [security-review.md](../security-review.md).

## Handover

### Summary

Recurring work is six idempotent CLI jobs run by Windows Task Scheduler through one audited
runner; the database is backed up with SQLite's online backup API, integrity-checked and
pruned; a security review of tasks 001–019 is recorded with two fixes.

### Architecture Notes

- `app/workflows/jobs.py`: `JOBS` (name → `Job(help, run)`); add a job there and the CLI
  and the scheduler script pick it up by name. `run_job` opens its own engine, runs the job
  in a session, prints a one-line summary (Task Scheduler's history shows the exit code),
  audits `job.completed {job, duration_ms}` / `job.failed {job, code, duration_ms}`. An
  unexpected exception is logged with its traceback and audited as `INTERNAL_ERROR`; its
  message is not printed.
- `app/services/backup_service.py`: `create_backup(database_url, dir, keep, now)`;
  `BackupError` (`BACKUP_FAILED`) for non-SQLite URLs, a missing file, or a copy that fails
  `PRAGMA integrity_check` (deleted).
- Offline behaviour: `send-reminders` and `backup` need no network; `collect-jobs` records a
  failed run per feed and exits 1 when no feed could be reached; `telegram-*` and
  `github-sync` exit 1 with 502-style messages; LLM features already answer 503. Each next
  scheduled run retries, and idempotency keys stop duplicates.
- `scripts/register-scheduled-tasks.ps1`: tasks under `\AI Career Platform\`, interactive
  logon (no stored password), `StartWhenAvailable`, network jobs `RunOnlyIfNetworkAvailable`,
  30-minute limit, no overlapping instances.

### Database Changes

None.

### API Changes

None. New settings `BACKUP_DIR`, `BACKUP_KEEP` (1–100); `.env.example` now documents the
Telegram, GitHub and backup settings.

### Frontend Changes

None.

### Test Results

- `tests/workflows/test_jobs.py` (12): the job list, completed jobs audited with duration,
  unconfigured integrations exit 1 with `CONFLICT`, `collect-jobs` stores postings, offline
  collection fails then succeeds on the next run, no feeds fails, backup job with retention,
  an unexpected error is audited without printing its message.
- `tests/services/test_backup_service.py` (7): complete verified copy, retention keeps the
  newest, a corrupt copy is deleted and fails, only an existing SQLite file can be backed up.
- Existing CLI tests unchanged and passing.
- Full suite 910 passed; ruff clean; `alembic check` clean.
- Live (scratch DB): `send-reminders` 0; three `backup` runs with `BACKUP_KEEP=2` leave two
  verified copies; `collect-jobs` (no enabled feed), `telegram-poll`, `github-sync`
  (unconfigured) exit 1 with their messages. The scheduler script was parse-checked only.

### Future Work

- Run `scripts/register-scheduled-tasks.ps1` (the user's decision; it changes the machine).
- Dependency vulnerability scanning and encryption at rest (security-review.md).
- A `GET` endpoint for the last run of each job (from the `job.*` audit events) for the UI.
