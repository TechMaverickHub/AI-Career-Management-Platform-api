# 015e: Recruiter-interaction actions

Status: ✅ Done.

## Goal

When a recruiter interaction is logged, find the actions it asks of the user (send a resume,
schedule a call, share details, apply, follow up), with any due date, and let the user
confirm or dismiss them. Fills the `extracted_actions` and `confirmation_status` columns
`database.md` reserved for this task.

## Key constraint: no LLM

CLAUDE.md and PROJECT.md forbid sending recruiter details or private conversations to an LLM
provider, and an interaction `message` is exactly that. So the "recruiter agent" here is
**deterministic and local**: keyword and date rules in `app/utils/recruiter_actions.py`. No
agent run, no prompt, nothing leaves the machine. (Ollama is local, but it is still an
"LLM provider" by the project's wording and the user is away; taking the strict reading is
the safe default. Recorded as a decision the user may revisit.)

## Choices (unattended; recommended defaults)

- Extraction runs automatically when an interaction with a message is logged (it is free and
  local); results are only **proposed**: `confirmation_status` `pending`.
- `POST recruiters/{id}/interactions/{interaction_id}/actions/confirm`: `confirmed`; if the
  interaction has no `next_follow_up`, it is set to the earliest due date among the actions.
- `.../actions/dismiss`: `dismissed`; nothing else changes.
- Nothing ever contacts the recruiter.

## Rules

- Action types: `send_resume`, `schedule_call`, `share_details`, `apply`, `follow_up`; at most
  one per type per message (first sentence that matches).
- Due date from the same sentence, relative to the interaction's date (UTC date): `today`,
  `tonight`, `EOD`, `tomorrow`, a weekday (`by Friday` → the next Friday after that date),
  `next week` (+7 days), `20 Dec` / `Dec 20` (that date, next year if already past).
- Evidence: the matching sentence, single-spaced, ≤ 200 characters (local only).

## Model and migration

`recruiter_interactions` gains `extracted_actions JSON` (default `[]`) and
`confirmation_status` CHECK `none|pending|confirmed|dismissed` (default `none`). Migration
`0019_recruiter_actions`; existing rows get `[]` / `none`.

## Edge cases

- No message or nothing found → `[]`, `none`; confirm/dismiss → 409 (`status`).
- Confirm/dismiss only from `pending` (409 otherwise, `details[0].message` = status).
- Interaction of another recruiter → 404.

## Security

- No network, no LLM. Audit: `recruiter.actions_extracted` (`{count, types}`),
  `recruiter.actions_confirmed` / `recruiter.actions_dismissed` (`{interaction_id}`); never
  message text or evidence.

## Files

New: `app/utils/recruiter_actions.py`, migration, tests. Modified: `app/models/recruiter.py`,
`app/services/recruiter_service.py`, `app/schemas/recruiters.py`, `app/api/v1/recruiters.py`,
`app/repositories/recruiters_repository.py` (get interaction), docs.

## Checklist

- [x] Rules
- [x] Model and migration
- [x] Service, schemas, routes
- [x] Tests, ruff, pytest, alembic check
- [x] Live check
- [x] Docs and handover

## Implementation decisions and deviations

- The due date is read relative to the interaction's **UTC** date; around midnight IST that
  can be a day off. Accepted: the user confirms (and can still edit `next_follow_up` later
  via a new interaction); noted under Future Work.
- The CHECK constraint was added to the migration by hand (`op.f` name), as in 0016.
- Rules tests live in `tests/utils/` with the other pure-rule tests.

## Summary

Logging a recruiter interaction now finds the actions its message asks for (send resume,
schedule a call, share details, apply, follow up) and their due dates with local rules, and
marks them `pending`. The user confirms (the earliest due date fills an empty follow-up date)
or dismisses them. No LLM and no network are involved: recruiter messages are private.

## Architecture Notes

- Pure rules in `app/utils/recruiter_actions.py`; the service only stores and decides.
- Deliberately not an LLM agent (project privacy rule). If the user later decides that a
  local Ollama model is acceptable for private text, an LLM extractor can replace the rules
  behind the same columns.

## Database Changes

Migration `0019_recruiter_actions`: `recruiter_interactions.extracted_actions` (JSON, default
`[]`) and `confirmation_status` (CHECK, default `none`). Round-trips; `alembic check` clean.

## API Changes

- Interactions (list and create) return `extracted_actions` and `confirmation_status`.
- New: `POST recruiters/{id}/interactions/{interaction_id}/actions/confirm` and `.../dismiss`.

## Frontend Changes

Show found actions under a logged interaction with "Confirm" / "Dismiss" while `pending`.

## Test Results

- `tests/utils/test_recruiter_actions.py`: one action per type with its sentence; nothing to
  do; evidence capped; due dates (EOD, tomorrow, next week, weekdays incl. same weekday,
  ordinal dates, month-first, past dates roll to next year, invalid dates, none).
- `tests/api/test_recruiter_actions.py`: auth; logging proposes actions with no LLM call;
  none/no message → `none` and 409 on confirm; confirm fills the follow-up; keeps a user's
  follow-up; dismiss changes nothing else; foreign/unknown → 404; audit has counts and types
  only, no message or name.
- Full suite **759 passed**; ruff clean; migration round-trip and `alembic check` clean.
- **Live check** (scratch DB): a logged email found send_resume (tomorrow), share_details and
  follow_up; confirm set the follow-up date; a second decision → 409.

## Future Work

- Read due dates in the user's local timezone.
- Optional local-model extraction if the user allows Ollama for private text.
