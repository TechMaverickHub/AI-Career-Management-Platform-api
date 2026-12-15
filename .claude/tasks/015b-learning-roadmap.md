# 015b: Learning roadmap agent

Status: ✅ Done.

## Goal

Generate a learning roadmap on request: which missing skills to learn first and a concrete
activity for each, and let the user adopt any item as a planned learning activity.

## Scope

- `POST /learning/roadmap/generate`: computes skill gaps deterministically, asks the LLM to
  order them and suggest activities, stores the roadmap (newest is current).
- `GET /learning/roadmap`: the current roadmap (404 if none yet).
- `POST /learning/roadmap/{roadmap_id}/items/{position}/adopt`: creates a planned learning
  activity from one item (user's choice: adopt endpoint, not automatic).

Out of scope: `skills/gaps` as an endpoint (still listed for 011), scheduled regeneration,
progress tracking against the roadmap beyond the adopted activity link.

## Decisions from the user

- Input: **job gaps + goals**. Gaps are missing skills counted across the latest score of each
  open job (`new`/`active`), most demanded first; goals are the profile's target roles and
  career goals plus approved career-memory goals.
- Adopting: an **adopt endpoint**; nothing is added until the user chooses.

## Assumptions

- Gap skills the user has added since the job was scored are dropped (compared by canonical
  skill key).
- At most the top 10 gaps are sent; the roadmap has 1–8 items.
- Sending gap skill names, target roles, sanitized career goals and approved goal memories is
  allowed: the assistant already sends the same data (014a/014b).

## Architecture decisions

- **Deterministic gaps** in `job_matching_service.skill_gaps` (owns scores; reuses the
  latest-score-per-job query, generalised to return the missing skills of open jobs).
- **Agent**: `app/agents/roadmap_planner.py`, one validated call through the shared
  `run_agent` (agent `learning`, workflow `roadmap`). Output
  `{items: [{skill, activity, reason, estimated_hours}]}`, `extra="forbid"`:
  - every `skill` must be one of the gap skills sent (unsupported-claim check), stored with
    the gap's spelling;
  - `activity` 1–200 characters (a learning activity title), `reason` 1–300,
    `estimated_hours` 1–200;
  - 1–8 items, no repeated skill + activity pair.
- **Model** `learning_roadmaps`: `id`, `items JSON` (each item also carries
  `adopted_activity_id`, null until adopted), `gaps JSON` (`[{skill, jobs}]`, the
  deterministic basis), `agent_run_id FK agent_runs SET NULL`, `created_at` (indexed). The
  newest row is current; older rows stay as history.
- **Service** `roadmap_service`: generate (409 with no gaps, no LLM call), get current,
  adopt. Adopt only on the current roadmap (409 otherwise), each item once (409 naming the
  existing activity), links the user's skill if one with the same key exists, and uses
  `learning_service.create_activity` (no duplicated creation logic). Audits
  `learning.roadmap_generated` (`{roadmap_id, run_id, items}`) and
  `learning.roadmap_item_adopted` (`{roadmap_id, position, activity_id}`); never text.

## Edge cases

- No evaluated open jobs, or every gap already learned → 409 `CONFLICT`, no run.
- Provider failure → 503 with `run_id`; the previous roadmap stays current.
- Position outside 1..n → 404. Unknown roadmap → 404.
- Adopting after a regeneration → 409 (`roadmap_id` is not current).

## Security

- Facts go through `Prompt.render` (sanitized); career goals are already sanitized by
  `build_snapshot_content`. No salaries, descriptions, contact data.
- Audit holds ids and counts only.

## Tradeoffs

- Storing items as JSON (not a child table) keeps the roadmap an immutable snapshot; adoption
  only sets one field per item. Querying items across roadmaps is not needed.

## Files to modify

- New: `app/models/learning_roadmap.py`, migration `0017_learning_roadmaps`,
  `app/repositories/learning_roadmap_repository.py`, `app/agents/roadmap_planner.py`,
  `prompts/learning_roadmap/v1.md`, `app/services/roadmap_service.py`, schemas in
  `app/schemas/learning.py`, routes in `app/api/v1/learning.py`, tests.
- Modified: `app/repositories/job_matches_repository.py`, `app/services/job_matching_service.py`,
  `app/models/__init__.py`, docs.

## Checklist

- [x] Gaps
- [x] Model and migration
- [x] Agent and prompt
- [x] Service, schemas, routes
- [x] Tests, ruff, pytest, alembic check
- [x] Live check
- [x] Docs and handover

## Implementation decisions and deviations

- **`learning_service.add_activity`** (adds and audits, no commit) was split out of
  `create_activity`, so adopting creates the activity and links it to the item in one
  transaction. `create_activity` keeps its behaviour.
- **`job_matches_repository`**: the latest-score-per-job query is shared
  (`_latest_per_job`) by matched skills (011) and the new missing skills of open jobs.
- **Fixed a flaky ordering bug from 014a** (needed to keep the suite reliable): a run's audit
  logs were ordered by `timestamp, id`, and `id` is a random UUID, so steps written in the same
  clock tick could come back swapped (`test_each_decision_is_a_linked_run` failed once). The
  relationship now breaks ties by SQLite `rowid` (insertion order); 15 repeated runs were clean.
  No migration (ordering only).
- Gap spelling is the first job's (jobs iterate by id), so it is stable.

## Summary

`POST /learning/roadmap/generate` computes skill gaps deterministically and has the LLM order
them with the user's goals into 1–8 items, each a free learning activity with a reason and
estimated hours. Items may only name gap skills. `GET /learning/roadmap` returns the newest
roadmap; `POST /learning/roadmap/{id}/items/{position}/adopt` turns an item into a planned
learning activity, once.

## Architecture Notes

- Gaps (`job_matching_service.skill_gaps`) are deterministic; the LLM only plans.
- One validated call through the shared `run_agent` (agent `learning`, workflow `roadmap`);
  no LangGraph graph.
- A roadmap is an immutable snapshot (JSON items); adoption only records the activity id.

## Database Changes

Migration `0017_learning_roadmaps`: the `learning_roadmaps` table. Round-trips (down and up)
and passes `alembic check`.

## API Changes

New: `GET /learning/roadmap`, `POST /learning/roadmap/generate`,
`POST /learning/roadmap/{roadmap_id}/items/{position}/adopt`.

## Frontend Changes

The learning screen shows the current roadmap with a "Generate" button (409 → "evaluate some
jobs first", 503 → provider message) and an "Add to my learning" button per item, disabled
once `adopted_activity_id` is set.

## Test Results

- `tests/agents/test_roadmap_planner.py`: gap spelling kept; rejects non-gap skills, empty and
  too many items, repeated activities, hours and length limits, extra fields.
- `tests/api/test_learning_roadmap.py`: auth; 404/409 without gaps and no LLM call; gaps
  ranked by demand with goals sent and no descriptions; skills added since scoring and closed
  jobs excluded; audited run; invented skill retried; failure keeps the current roadmap;
  adopting once (planned activity, linked id, audit), linking a skill added since; adopt rules
  (replaced roadmap 409, bad position 404/422, unknown roadmap 404).
- Full suite **699 passed**; ruff check/format and `alembic check` clean.
- **Live check** (127.0.0.1, scratch DB, `GROQ_API_KEY` cleared, Ollama off): roadmap 404,
  generate 503 with a failed `learning/roadmap` run, adopt unknown 404, position 0 → 422, the
  three routes in OpenAPI.
- Not verified: a real provider's roadmap.

## Future Work

- `GET skills/gaps` (listed for 011) could expose `skill_gaps` directly.
- Show progress on the roadmap from the adopted activities' status.
- 015c–015e.
