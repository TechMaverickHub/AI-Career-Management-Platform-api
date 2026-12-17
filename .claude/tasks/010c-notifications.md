# 010c — Notifications (in-app)

Status: ✅ Done. Phase P1. Branch `task/010c-notifications` off `dev`. The last part of
the original task 010.

## Goal

Keep in-app notifications the user can list and mark read, and produce the first real ones:
reminders for follow-ups that are due and for interviews coming up.

## Scope

In:
- Model `notifications`, migration `0011`.
- `GET /notifications`, `PATCH /notifications/{id}/read`, `POST /notifications/read-all`.
- `notification_service.notify(...)`, an idempotent way for any module to add a
  notification.
- A deterministic reminder job, `reminder_service.generate_reminders`, run with
  `uv run python -m app.cli send-reminders`.
- An `unread` count in the dashboard overview.

Out:
- Scheduling the reminder job: task 020 decides between APScheduler and Windows Task
  Scheduler; either one calls the same function or command.
- Telegram delivery (task 017). The `channel` column accepts `telegram`, but nothing creates
  Telegram notifications yet.
- A create-notification endpoint: the api-spec has none. Notifications come from the system,
  not the user.

## Why a reminder job now

The documented endpoints only read and mark notifications. Without a producer, the list would
always be empty and the read endpoints untestable in real use. The documented producer is "local
notifications" by the scheduler (architecture, Background workflows). The two reminders below
use data that already exists (`next_follow_up` from 007, `scheduled_at` from 010b) and are
deterministic. The command form works with either scheduler choice in 020.

## Architecture decisions

- **Columns:**
  - `notification_type` CHECK `follow_up_due|interview_upcoming`; later producers add types
    in their own migrations
  - `title` ≤ 200, `message` ≤ 1,000
  - `priority` CHECK `low|normal|high` (default `normal`)
  - `channel` CHECK `in_app|telegram` (default `in_app`)
  - `entity_type`, `entity_id`: what the notification is about, so the frontend can link to it
  - `idempotency_key` ≤ 200, UNIQUE, nullable (one-off notifications need none)
  - `read_at`, `created_at`
- **`notify(...)`:** with a key that already exists it returns `None` and creates nothing.
  Re-running the job never duplicates (architecture, Reliability).
- **Reminder keys:**
  - `follow_up:{application_id}:{next_follow_up}`: moving the date gives a new reminder;
    re-running on the same day doesn't.
  - `interview:{interview_id}:{scheduled_at ISO}`: rescheduling gives a new reminder.
- **Reminder rules:**
  - Follow-ups: open applications with `next_follow_up` ≤ today, the same rule as the
    dashboard's `follow_ups_due`. Priority `normal`.
  - Interviews: `scheduled_at` in the next 24 hours. Priority `high`.
- **Reminder text:** company, role and the date. It is local only and never leaves the machine;
  Telegram delivery (017) must sanitize before sending.
- **Reading:**
  - `PATCH /{id}/read` sets `read_at` once and keeps the first time, so it can be retried.
  - `read-all` returns `{updated}`.
- **List:**
  - Newest first (`created_at` desc, then id); no sort parameter, since a notification list is
    read newest first.
  - Filters: `read` (true/false), `priority`, `notification_type`. Paginated.
- **Audit:**
  - The job records `notifications.generated` (`{follow_up_due, interview_upcoming}` counts).
  - Marking read is not audited; it is noise, not a decision.
- **Dashboard:** `notifications {unread}`.

## Files

Create: `app/models/notification.py`, `app/repositories/notifications_repository.py`,
`app/services/{notification_service,reminder_service}.py`, `app/schemas/notifications.py`,
`app/api/v1/notifications.py`, `migrations/versions/0011_notifications.py`,
`tests/api/test_notifications.py`, `tests/services/test_reminders.py` (or in the API test file).

Modify: `app/models/__init__.py`, `app/api/router.py`, `app/cli.py`,
`app/{repositories/applications_repository,services/application_service}.py` (list due
follow-ups), `app/{repositories/interviews_repository,services/interview_service}.py` (list
interviews in a window), `app/{schemas/dashboard,services/dashboard_service}.py`, docs.

## Implementation plan

1. Model, migration 0011, `alembic check`.
2. Repositories, services, schemas, routes, CLI, dashboard.
3. Tests:
   - auth on every route
   - `notify` idempotency
   - reminders: which follow-ups and interviews qualify; re-runs create nothing; a moved date
     or reschedule creates a new one
   - list filters and order, pagination
   - mark read is idempotent; read-all count; 404
   - dashboard unread count
   - the CLI command
4. ruff, pytest, live check; docs and handover.

## Edge cases and security

- A follow-up on a final application (`accepted`, `rejected`, `withdrawn`) never reminds.
- An interview in the past or more than 24 hours away doesn't remind; an unscheduled one
  never does.
- `read=false` lists unread; mark read on an already-read notification keeps `read_at`.

## Risks

| Risk | Mitigation |
|---|---|
| Nothing runs the job until 020 | Documented; the command can be scheduled by hand today |
| Reminder text holds company and role names | Local only; 017 must sanitize before sending to Telegram |

## Future improvements

- Scheduling (020), Telegram delivery (017), more producers (approvals 012, Naukri 019).
- Deleting or expiring old notifications.

## Checklist

- [x] Model, migration 0011, `alembic check`
- [x] Repositories, services, schemas, routes, CLI, dashboard
- [x] Tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- **Reminder tests** live in `tests/api/test_notifications.py`, not a separate services file;
  they need the API to create applications and interviews.
- **Shared queries:** `application_service.list_follow_ups_due` and `count_follow_ups_due`
  share one `_follow_ups_due()` filter (the dashboard rule and the reminder rule can't drift),
  backed by a new `applications_repository.find_all`. `interview_service.list_scheduled_within`
  uses the new `interviews_repository.scheduled_between`.
- **Interview reminder keys** use the UTC time to the minute.
- **Test fixture fix:** notifications made in a row can share `created_at` on Windows' clock,
  and the tie-break by random id then made the order-sensitive tests flaky. The fixture sets
  distinct times. The endpoint was already deterministic: the same order on every request,
  with stable pages.
- **`tasks.md`:** row 017 now notes sanitizing notification text, and row 020 includes
  scheduling `send-reminders`.

## Handover

### Summary

In-app notifications can be listed (newest first, filtered by read state, priority and type)
and marked read, one at a time or all at once. They are produced by an idempotent reminder job,
`uv run python -m app.cli send-reminders`. It reminds about follow-ups that are due and
interviews in the next 24 hours, and reruns add nothing until a date moves. The dashboard shows
the unread count. This completes the original task 010 and phase P1.

### Architecture Notes

- **`notification_service.notify(session, NewNotification)`:** the one way to add a
  notification. A used idempotency key returns `None`, and the UNIQUE column backs that check.
  It doesn't commit, so a producer commits its whole run at once.
- **`reminder_service.generate_reminders`:** reads through the owning services (applications,
  interviews), never their tables. It records one audit event with counts, then commits. Task
  020 schedules this function or the command.
- **`mark_read`:** commits only when something changed. `read-all` is one `UPDATE … WHERE
  read_at IS NULL`.

### Database Changes

Migration `0011_notifications` (see [database.md](../database.md)).

### API Changes

- `GET /api/v1/notifications`, `PATCH /api/v1/notifications/{id}/read`,
  `POST /api/v1/notifications/read-all`.
- The CLI command `send-reminders`.
- Dashboard overview gains `notifications {unread}`.

### Frontend Changes

- **Notification bell:** the count comes from `dashboard/overview.notifications.unread`; list
  unread with `read=false`.
- **Linking:** link with `entity_type` + `entity_id` (`application` or `interview`).
- **Marking read:** call `PATCH …/read` on open, and `read-all` for "mark all read".

### Test Results

`uv run pytest -q`: 439 passed (104 s; the test-speed branch isn't merged). ruff and
`alembic check`: clean.

The new tests cover:
- **Endpoints:**
  - auth on every route
  - there is no create endpoint (405)
  - list order and filters; pagination and bad parameters
  - mark read keeps the first time; 404
  - read-all counts only unread, and the dashboard unread count follows
- **Reminders:**
  - `notify` idempotency, and one-offs with no key
  - which follow-ups (due, not future, not on a final application) and interviews (within 24
    hours, not later, past or unscheduled) remind
  - reruns create nothing, while a moved follow-up and a rescheduled interview do
  - the audit holds counts only
  - the `send-reminders` command

Live check with uvicorn, a scratch database and the real CLI:
- the first `send-reminders` run → 1 follow-up and 1 interview reminder; the second → 0 and 0
- the listed text was correct
- marking one read, then `read-all` → `{"updated":1}`
- unread went from 2 to 0

Files:
- `app/models/{__init__,notification}.py`
- `app/repositories/{notifications_repository,applications_repository,interviews_repository}.py`
- `app/services/{notification_service,reminder_service,application_service,interview_service,dashboard_service}.py`
- `app/schemas/{notifications,dashboard}.py`
- `app/api/v1/notifications.py`, `app/api/router.py`, `app/cli.py`
- `migrations/versions/0011_notifications.py`
- `tests/api/test_notifications.py`
- `.claude/{api-spec,database,tasks}.md`

### Future Work

- **Scheduling:** schedule `send-reminders` (020).
- **Telegram delivery:** with sanitized text (017).
- **More producers:** approvals (012), Naukri challenges (019).
- **Old notifications:** expire or delete them.
- **Test speed:** the test-speed branch `claude/quirky-leavitt-695223` is now committed, based
  on task 007; it isn't merged here yet.
