# 015d: Alternative profile-optimizer suggestion

Status: ✅ Done.

## Goal

`POST /profile-optimizer/recommendations/{id}/alternative`: the LLM writes a different
version of a pending Naukri-section suggestion (headline or key skills), held to the same
evidence-only rules as the deterministic one. The alternative is a new pending
recommendation; the user still decides.

## Choices (unattended; recommended defaults)

The user asked to continue without them and to take recommended options. Decisions taken:
- Only pending `headline` and `key_skills` recommendations get alternatives. The structured
  sections (`verified_skill`, `career_memory`) → 409, as with edit.
- The alternative **supersedes** the original (one pending suggestion per section, as 012
  already enforces through `propose`). Rejecting it does not bring the old one back; the user
  can re-run evaluate.
- Same evidence rules as `rules-1.0`: a headline names only **verified** skills, target roles
  and the experience figure; key skills are only the user's own skills (≤ 20, no repeats).

## Architecture decisions

- Agent `app/agents/profile_writer.py`, one validated call through `run_agent` (agent
  `profile`, workflow `alternative`). Output `{content, reason, skills_used}`:
  - must differ from the current suggestion (case and spacing ignored);
  - `reason` 1–500 (the recommendation's `reason` column);
  - headline: ≤ 250 characters, `skills_used` ⊆ verified skills and each named in the text,
    every number one of the facts' numbers (experience years);
  - key skills: comma-separated, each item one of the user's skills (stored in its spelling),
    1–20, no repeats; `skills_used` must equal the listed skills.
- Facts: section, current suggestion, target roles, experience years, skills
  (`{name, verified, jobs_matching}`). No salary, no goals text.
- `Draft` gains an optional `prompt_version` (default `rules-1.0`), so an LLM-written
  recommendation records `profile_alternative/v1`. Confidence: the original's (same evidence).
  Evidence: the original's, plus `{"alternative_to": <id>, "run_id": <id>}`.
- Service `profile_optimizer_service.alternative`; audit `recommendation.created` (section only,
  as all recommendations) and the agent run.

## Edge cases

- Not pending → 409 (status); unknown → 404; structured section → 409.
- The LLM repeats the current text → invalid → retried/fallback; if all fail, 503.
- Provider failure → 503 with `run_id`; the original stays pending.

## Security

- Facts sanitized by `Prompt.render`. Audit holds ids and section only.

## Files

New: `app/agents/profile_writer.py`, `prompts/profile_alternative/v1.md`, tests.
Modified: `app/services/profile_recommendation_service.py` (Draft.prompt_version),
`app/services/profile_optimizer_service.py`, `app/api/v1/profile_optimizer.py`, docs.

## Checklist

- [x] Agent and prompt
- [x] Service and route
- [x] Tests, ruff, pytest
- [x] Live check
- [x] Docs and handover

## Implementation decisions and deviations

- `experience_years` is sent formatted (`4`, not `4.0`) so the headline's number check
  matches how the figure reads.
- Key-skill items are stored in the user's own spelling and `skills_used` is set from the
  list, whatever the model returned.
- If the alternative equals the last approved content, `propose` creates nothing: 409.

## Summary

`POST /profile-optimizer/recommendations/{id}/alternative` asks the LLM for a different
headline or key-skills list. Validation enforces the deterministic rules' evidence limits;
the result becomes the pending suggestion (the old one is superseded) and goes through the
normal approve/reject/edit flow and the one-update-a-day queue.

## Architecture Notes

- One validated call through `run_agent` (agent `profile`, workflow `alternative`).
- `Draft.prompt_version` (default `rules-1.0`) records where a suggestion came from.

## Database Changes

None.

## API Changes

New: `POST /profile-optimizer/recommendations/{id}/alternative` (201).

## Frontend Changes

"Suggest another" on a pending headline/key-skills card; the response replaces the card (the
old one is `superseded`). `prompt_version` tells rule-based and LLM-written suggestions apart.

## Test Results

- `tests/agents/test_profile_writer.py`: evidence-only headline accepted; key skills
  respelled; rejects unchanged text, blank, unverified or unnamed skills in a headline,
  numbers not in the facts, over-long headlines, unknown or repeated key skills, blank
  reason, extra fields.
- `tests/api/test_profile_alternative.py`: auth; replaces the pending headline (superseded,
  confidence kept, evidence link, facts, audited run); approved alternative queues an update;
  unverified headline skill retried; not pending 409, unknown 404, structured section 409,
  no LLM calls for refusals; failure leaves the original pending.
- Full suite **734 passed**; ruff clean; no migration.
- **Live check** (scratch DB, no provider): 503 with a failed `profile/alternative` run,
  original still pending, unknown 404.
- Not verified: a real provider's alternative.

## Future Work

- Let the user give a hint ("shorter", "lead with LangGraph") with the request.
