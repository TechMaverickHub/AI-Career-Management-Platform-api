# 017: Telegram adapter with sender verification

Status: ✅ Done.

## Goal

Reach the user on Telegram: a reminder digest from the in-app notifications, and approval
decisions on pending profile recommendations by command, accepted only from the configured
user in the configured chat.

## Choices (user away; recommended defaults, recorded for review)

- **Official Telegram Bot API** over HTTPS (`https://api.telegram.org/bot<token>/<method>`):
  `sendMessage` (`chat_id`, `text`) and `getUpdates` (`offset`, `timeout=0`,
  `allowed_updates=["message"]`). Responses are `{ok, result}` or
  `{ok: false, error_code, description}`.
- **Polling, not a webhook**: the app runs locally with no public URL. A poll is on demand
  (`POST telegram/poll`, CLI `telegram-poll`); scheduling is task 020.
- **Configuration in `.env`**: `TELEGRAM_BOT_TOKEN` (secret), `TELEGRAM_CHAT_ID`,
  `TELEGRAM_USER_ID`. All three or Telegram is "not configured" (409).
- **Sender verification**: a message is accepted only if `chat.id` is the configured chat
  **and** `from.id` is the configured user **and** it is not a forward and it is at most
  10 minutes old (a stale or replayed command is not acted on). Everything else is ignored,
  counted and audited without ids or text.
- **What is sent is sanitized by construction**: the reminder digest has counts only
  ("2 follow-ups due, 1 interview in the next 24 hours"); no company, role or recruiter.
  Pending approvals are listed by short reference and section; the suggested text is shown
  through `sanitize_text` for `headline`, `key_skills` and `verified_skill` (the user's own
  profile wording), never for `career_memory` (personal constraints).
- **Commands**: `/pending`, `/approve <ref>`, `/reject <ref>`, `/help`. `ref` is the first
  8 characters of the recommendation id, matched among pending ones. Approval uses the same
  service as the API with `decided_by="telegram"`. Approving a Naukri section only queues the
  update (nothing is submitted anywhere). No edit by Telegram.
- **Idempotency**: the next `getUpdates` offset is stored; each update is handled once. Each
  notification is put in a digest once (`telegram_sent_at`).

## Architecture

- `app/integrations/telegram/client.py`: `TelegramClient(token, transport)` with
  `send_message`, `get_updates`; errors translated to `TelegramError(kind)`; the token is
  only in the URL path, never logged (httpx's own request log is raised to WARNING, since it
  logs URLs).
- `TelegramGateway` protocol for the service; `app.state.telegram` (None when not
  configured); tests use `FakeTelegram`.
- `telegram_service`: `status`, `deliver_reminders`, `poll`; command handlers in a table.
- `IntegrationError` (502 `INTEGRATION_ERROR`, `details[0].field = "telegram"`, the kind as
  message), as planned in api-spec.
- Models: `telegram_state` (single row: `update_offset`, `last_polled_at`,
  `last_delivered_at`); `notifications.telegram_sent_at`. Migration 0021.

## API

- `GET telegram/status`: `{configured, last_polled_at, last_delivered_at}`.
- `POST telegram/deliver`: sends one digest of undelivered unread reminders from the last
  7 days; `{sent: bool, notifications}`. Nothing to send → `sent: false`, no message.
- `POST telegram/poll`: handles new messages; `{received, accepted, ignored}`.

## Edge cases

- Ambiguous or unknown `ref`, or a non-pending recommendation: a fixed reply, nothing
  decided.
- A failed send after a decision: the decision stands (it was committed first); the error is
  reported as 502.
- A poll failing midway keeps the offset of the updates handled so far.

## Security

- Never sends contact details, recruiter data, company/role names in reminders, memory
  content, resumes or conversations.
- Token never in logs, responses or audit. Audit metadata: counts and command names only.

## Checklist

- [x] Client, error translation, httpx log level
- [x] Settings, models, migration
- [x] Service: deliver, poll, verification, commands
- [x] Routes, CLI
- [x] Tests, ruff, pytest, alembic check
- [x] Live check (no Telegram configured; no outbound call)
- [x] Docs and handover

## Deviations

- `profile_optimizer_service.approve/reject` and `record_decision` gained `decided_by`
  (default `api`), so the existing `profile_approvals.decided_by` column is finally filled
  with `telegram` for Telegram decisions.
- Added CLI commands `telegram-deliver` and `telegram-poll` (for task 020's scheduler) and a
  `502` entry in the OpenAPI error descriptions.
- `.claude/CLAUDE.md` Commands lists the new CLI commands.

## Handover

### Summary

A configured Telegram bot gets a counts-only reminder digest (`POST telegram/deliver`) and
answers `/pending`, `/approve <ref>`, `/reject <ref>`, `/help` (`POST telegram/poll`), only
from the configured user in the configured chat, fresh and not forwarded.

### Architecture Notes

- `app/integrations/telegram/client.py`: `TelegramClient` (httpx, token only in the URL
  path, fixed error text), `TelegramGateway` protocol, `IncomingMessage`, `TelegramLink`
  (gateway + chat id + user id), `build_telegram(settings)` (None unless all three are set).
  `app.state.telegram`, dependency `Telegram`; tests use `tests.fakes.FakeTelegram`.
- `app/core/logging.py` raises the `httpx` logger to WARNING: its INFO line prints the
  request URL, which holds the bot token.
- `telegram_service`: commands in a table (`_COMMANDS`); verification in `_verified`; the
  offset is committed before each command so a failure never replays it; a reply that fails
  after a decision reports 502 but the decision stands.
- `IntegrationError` (502) in `app/core/exceptions.py` for Telegram now and GitHub in 018.

### Database Changes

Migration `0021_telegram`: table `telegram_state`; column `notifications.telegram_sent_at`.
Round-trip tested; `alembic check` clean.

### API Changes

`GET telegram/status`, `POST telegram/deliver`, `POST telegram/poll`.

### Frontend Changes

Settings page can show Telegram status and offer "send digest" / "check commands"; handle
409 (not configured) and 502 `INTEGRATION_ERROR`.

### Test Results

- `tests/integrations/test_telegram_client.py` (13): URLs and bodies, the 4096-character
  cut, update mapping (forwards, non-message updates), error kinds without the token,
  configuration needs all three values, httpx logger level.
- `tests/api/test_telegram.py` (21): auth, not configured, counts-only digest sent once
  (no company or role text), failed send keeps reminders unsent, unverified messages (other
  chat, other sender, forwarded, stale, future) ignored with nothing decided, sanitized
  `/pending` (email masked, career memory hidden), approve/reject by reference with
  `decided_by=telegram` and the update queued, bad references decide nothing, help,
  each update once, poll failure 502, failed reply keeps decision and offset.
- `tests/core/test_cli.py`: Telegram commands refuse without configuration.
- Full suite 828 passed; ruff clean; migration round-trip; `alembic check` clean.
- Live (uvicorn, scratch DB at 0021, Telegram not configured): status `configured: false`,
  deliver/poll 409, 502 documented in OpenAPI; CLI `telegram-poll` exits 1 with a message.

### Future Work

- Scheduled delivery and polling (task 020).
- Pending-approval notifications pushed when a draft is created (needs a notification type).
