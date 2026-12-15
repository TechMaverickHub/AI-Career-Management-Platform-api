# 019: Naukri update state machine, queue APIs, screenshot verification records

Status: ✅ Done.

## Goal

Drive an approved Naukri update (headline, key skills) from the queue to a verified change on
the user's profile, through explicit states the Windows helper (Playwright, a separate client)
and the user report. The backend never touches Naukri: the helper fills the content, the
**user** clicks Save, and a screenshot verification record closes the item.

## States (architecture.md) and who moves them

012 creates items as `approved` (waiting) or `queued`. `draft`, `validated` and
`pending_approval` are covered by the recommendation's own lifecycle and are not used by the
queue.

| Action (endpoint) | From | To | By |
|---|---|---|---|
| `next` (promotion) | `approved` | `queued` (oldest, if none queued today) | helper poll |
| `next` / `start` (age) | `approved`, `queued` | `expired` (approval older than 14 days) | system |
| `start` | `queued` | `local_revalidation`, or `stale` if revalidation fails | helper |
| `filled` | `local_revalidation` | `ready_for_review` | helper |
| `saved` | `ready_for_review` | `user_saved` | user (clicked Save on Naukri) |
| `verification` | `user_saved` | `verified` (content matched) or `failed` | helper |
| `challenge` | `local_revalidation`, `ready_for_review`, `user_saved` | `manual_action_required` (+ high notification) | helper |
| `fail` | `local_revalidation`, `ready_for_review`, `user_saved` | `failed` | helper |
| `retry` | `manual_action_required`, `failed` | `queued` | user |
| `cancel` | `approved`, `queued`, `ready_for_review`, `manual_action_required` | `rejected` | user |

`verified`, `rejected`, `expired`, `stale` are final. Anything else → 409 `CONFLICT` with
the current status.

## Choices (user away; recommended defaults)

- **Revalidation is server-side and deterministic** at `start`: the item is `stale` if its
  recommendation is no longer `approved` or a newer approved update exists for the same
  section (it would overwrite this one); `expired` if the approval is older than 14 days
  ("outdated approvals need reapproval").
- **Transitions are atomic** (`UPDATE ... WHERE status IN (from)`), so two helper processes
  cannot both claim an item.
- **Screenshot verification records** hold metadata only: `screenshot_sha256`, an optional
  local `screenshot_ref` (file name on the user's machine), `content_matched`,
  `captured_at`. The screenshot itself never reaches the API or leaves the machine.
- **Challenge kinds** `captcha | otp | login | unexpected`: the flow stops, the item is kept,
  and a `naukri_action_required` notification (priority high) is created (new notification
  type: CHECK change).
- Helper text (`reason`) passes through `sanitize_text` and is capped at 500 characters.
- Every transition is audited (`profile_update.transitioned {from, to, action}`).

## Architecture

- `app/services/naukri_update_service.py`: transition table (`_TRANSITIONS`), `next_update`,
  `start`, `report` actions, verification; uses `profile_optimizer_repository`.
- `app/models/profile_optimizer.py`: `ProfileUpdateVerification`.
- Routes in `app/api/v1/naukri_updates.py` under `profile-optimizer/updates`.
- Migration 0023: `profile_update_verifications`; notifications CHECK gains
  `naukri_action_required`.

## Edge cases

- `next` with nothing queued returns `data: null`.
- A second `verification` on a verified item → 409; a mismatch fails the item (retry
  re-queues it).
- `retry` sets `queued_at` to now, so it counts as today's update.

## Security

- No Naukri call, no Save click, no upload. No screenshot bytes are accepted.

## Checklist

- [x] Model, migration (verification table, notification CHECK)
- [x] Service: transitions, promotion, expiry, revalidation, verification, challenge
- [x] Routes and schemas
- [x] Tests, ruff, pytest, alembic check
- [x] Live check
- [x] Docs and handover

## Deviations

- Promotion also waits while another update is in progress (`queued` … `manual_action_required`),
  not only for the day's slot: one update at a time keeps the helper simple and Naukri calm.
- `profile_optimizer_service._local_midnight` became public `local_midnight` (shared by the
  promotion rule, no duplicate).
- `captured_at` reuses `app.schemas.jobs.UtcDatetime`, so it is returned in UTC.
- The `notifications.notification_type` CHECK gains `naukri_action_required` (hand-written in
  0023; the downgrade deletes those notifications first).

## Handover

### Summary

Approved Naukri updates move through an explicit, audited state machine driven by the helper
and the user, from the daily queue to a verified change recorded by screenshot metadata; a
CAPTCHA/OTP/unexpected page stops the flow, keeps the update and notifies the user.

### Architecture Notes

- `app/services/naukri_update_service.py`: `_TRANSITIONS` table (add an action there),
  `next_update` (expire, promote, return), `start` (claim + revalidate), `report`,
  `challenge`, `verify`. Every move is
  `profile_optimizer_repository.transition_update` (atomic `UPDATE ... WHERE status IN`).
- Routes `app/api/v1/naukri_updates.py`, registered before the profile optimizer router; the
  four body-less report actions share one route factory.

### Database Changes

Migration `0023_naukri_update_verifications`: table `profile_update_verifications`;
notifications CHECK change. Round-trip tested with the CHECK verified; `alembic check` clean.

### API Changes

`GET profile-optimizer/updates`, `GET .../updates/next`, `GET .../updates/{id}`, and
`POST .../updates/{id}/start|filled|saved|verification|challenge|fail|retry|cancel`.

### Frontend Changes

A queue page (list, retry, cancel, "I saved it"); the helper uses `next`, `start`, `filled`,
`challenge`, `fail`, `verification`. New notification type `naukri_action_required`.

### Test Results

- `tests/api/test_naukri_updates.py` (30): auth on every route, the full happy path with
  audited transitions and UTC `captured_at`, mismatch → failed → retry, every action out of
  order → 409 with the status, atomic second claim, 404, challenge keeps the item and
  notifies (high), sanitized and capped failure reasons, verification validation (uppercase
  hash, naive time, an image field refused), one update per day and none while one is in
  flight, a newer approval makes the older stale, 14-day expiry, list filter.
- Full suite 893 passed; ruff clean; migration round-trip; `alembic check` clean.
- Live (uvicorn, scratch DB at 0023): next → start → filled → challenge → retry → start →
  filled → saved → verification 201 `verified`; a further `saved` 409; one
  `naukri_action_required` notification listed.

### Future Work

- The Windows helper itself (separate client) and its documentation of these calls.
- Scheduled expiry/promotion without a helper poll (task 020).
