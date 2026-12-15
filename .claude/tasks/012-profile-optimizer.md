# 012 — Profile optimizer: evidence-only rules and the approval flow

Status: ✅ Done. Phase P2. Branch `task/012-profile-optimizer` off `dev`.

## Goal

Generate profile recommendations from deterministic, evidence-only rules, and let the user
approve, reject or edit them. Approved Naukri-section changes become update-queue items (at
most one queued per day). A refused change to a verified skill becomes a draft, and approving
it applies the change. The AI proposes, the user decides (PROJECT.md); nothing is ever sent to
Naukri here.

## Decision taken with the user (2026-12-15)

Rules are **evidence-only**: built from data already stored, never claiming a skill the user
can't back up. There is no LLM until 013–015, and no copy of the Naukri profile until 019.

## Scope

In:
- Models `profile_recommendations`, `profile_approvals`, `profile_update_queue`; migration
  `0013`.
- **Rules** (`app/utils/profile_rules.py`, pure):
  - **`key_skills`:** the user's skills, verified first, then by demand (the number of jobs
    whose latest match lists the skill as matched), then by name; at most 20.
  - **`headline`:** a fixed template from the first target role, years of experience and up to
    3 verified skills by demand. Needs a target role.
  - **Missing profile fields:** flagged in the evaluate response, reusing
    `career_profile_service.missing_fields`. They are flags, not recommendations: there's no
    content to approve.
- **Endpoints:**
  - `POST profile-optimizer/evaluate`
  - `GET profile-optimizer/recommendations`, `GET …/recommendations/{id}`
  - `POST …/{id}/approve`, `…/{id}/reject`, `…/{id}/edit`
- **The verified-skill approval path:** a refused `PATCH /skills/{id}` creates a pending
  `verified_skill` draft; approving it applies the change.

Out:
- `…/alternative` (015).
- The Naukri state machine past `approved`/`queued`, and the queue APIs (019).
- Telegram approvals (017).
- Promoting waiting approved items to `queued` on a later day: 019's queue processing or the
  020 scheduler. 012 only decides `queued` vs `approved` at approval time.
- Snapshot source `optimizer`: no recommendation here changes the career profile, so nothing
  writes such a snapshot yet.

## Architecture decisions

- **`profile_recommendations`:**
  - `section` CHECK `key_skills|headline|verified_skill`
  - `original_content` (nullable), `suggested_content` (TEXT)
  - `reason` (a fixed sentence per rule), `supporting_evidence` JSON
  - `confidence` INT 0–100
  - `status` CHECK `pending|approved|rejected|superseded|expired`
  - `prompt_version`, holding the rule version `rules-1.0`; the documented column name is kept
    for the LLM later
  - `entity_type`, `entity_id` (the skill, for `verified_skill`)
  - `proposed_changes` JSON (`{name?, proficiency?}`, for `verified_skill` only)
  - `created_at`, `expires_at` (created + 14 days), `updated_at`
- **`profile_approvals`** (append-only decision history):
  - `recommendation_id` FK CASCADE
  - `decision` CHECK `approved|rejected|edited`, `edited_content`
  - `decided_at`: the documented `approved_at` is renamed, because it also records rejects
    and edits
  - `decided_by` CHECK `api|telegram`; always `api` here
- **`profile_update_queue`:**
  - `recommendation_id` FK, `idempotency_key` UNIQUE (`profile_update:{recommendation_id}`)
  - `section`, `approved_content`
  - `status` CHECK holds every documented Naukri state in lower case
    (`draft|validated|pending_approval|approved|queued|local_revalidation|ready_for_review|user_saved|verified|rejected|expired|stale|failed|manual_action_required`),
    so 019 needs no migration for it
  - `queued_at`, `created_at`, `processed_at`, `failure_reason`
- **One queued per day:** on approve, the item is `queued` if no item has `queued_at` since
  local midnight, else `approved` (waiting). The local date is the user's date, as for
  applications.
- **Re-evaluating:**
  - For each section, if the new suggestion equals the pending one, nothing changes.
  - If it differs, the pending one becomes `superseded` and a new one is created.
  - If it equals the last approved content for that section, nothing is created (already
    accepted).
  - `original_content` is the last approved content for the section, or null.
- **Expiry:** pending recommendations past `expires_at` become `expired` before evaluate, list,
  details and decisions. An expired one can't be approved (409).
- **Decisions:** allowed only on `pending` (else 409 `CONFLICT`).
  - **Edit:** replaces `suggested_content`, records `edited` with the new text, and stays
    `pending`, so it needs re-approval (api-spec). `verified_skill` drafts can't be edited
    (409): their change is structured, so reject it and make a new change.
  - **Approve:** a Naukri section → a queue item. `verified_skill` → `skill_service` applies the
    proposed changes (name uniqueness rechecked → 409 if taken now; a deleted skill → 404),
    audited as `skill.change_approved`.
- **Verified-skill drafts:**
  - Created by `skill_service` through `profile_recommendation_service`, a storage-level
    service that doesn't import `skill_service`, so there's no cycle.
  - One pending draft per skill: a newer refused change supersedes the older draft.
  - The 409 `APPROVAL_REQUIRED` gains a second detail, `{field: "recommendation_id", message:
    <id>}`, so the client can open the draft.
- **Audit:**
  - `optimizer.evaluated` (`{created, superseded, unchanged}`)
  - `recommendation.created` (for verified-skill drafts)
  - `recommendation.approved` / `rejected` / `edited` (`{section}`)
  - `profile_update.queued` (`{status}`)
  - `skill.change_approved` (`{fields}`)

  Content is never written to the audit log.
- **Confidence:**
  - `key_skills`: the share of suggested skills that are verified.
  - `headline`: 50, + 25 with experience, + 25 with at least one verified skill.
  - `verified_skill` drafts: 100 (the user's own request).

## Files

Create:
- `app/models/profile_optimizer.py`
- `app/utils/profile_rules.py`
- `app/repositories/profile_optimizer_repository.py`
- `app/services/{profile_recommendation_service,profile_optimizer_service}.py`
- `app/schemas/profile_optimizer.py`
- `app/api/v1/profile_optimizer.py`
- `migrations/versions/0013_profile_optimizer.py`
- `tests/utils/test_profile_rules.py`, `tests/api/test_profile_optimizer.py`

Modify:
- `app/models/__init__.py`, `app/api/router.py`, `app/core/exceptions.py`
- `app/services/skill_service.py`, `app/repositories/{skills_repository,job_matches_repository}.py`
- `tests/api/test_skills.py` (the 409 now creates a draft)
- docs

## Edge cases and security

- No skills → no `key_skills`. No target role → no `headline`, and the role shows as missing.
- A headline over 250 characters: drop skills from the end until it fits.
- Approving twice → 409. The queue's idempotency key also makes a retried approve unable to
  create two items.
- Recommendation text holds role and skill names only: no contact details, no salary.

## Risks

| Risk | Mitigation |
|---|---|
| Without the Naukri baseline (019), `original_content` is often null | It is the last approved content when there is one; 019 fills in the real baseline |
| Waiting approved items never become queued until 019 | Documented; they keep their order (`created_at`) |

## Checklist

- [x] Models, migration 0013, `alembic check`
- [x] Rules with unit tests
- [x] Services, routes, verified-skill draft path
- [x] API tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Implementation decisions and deviations

- **Updated_at:** `profile_recommendations` gained `updated_at` (`TimestampMixin`). It orders
  "last approved content", and a recommendation changes state after it is created.
- **`approved_at` → `decided_at`:** the documented column is renamed because the table records
  rejects and edits too (database.md updated).
- **Expiry on edit:** an edit restarts the 14-day expiry, because the user just wrote the
  content.
- **Skill demand:** counted per scored job from its newest score's `matched_skills`, by
  canonical skill key, so "python" and "Python" count together.
  `job_matching_service.skill_demand` owns it, since scores belong to job matching.
- **Draft creation without a cycle:** `profile_recommendation_service` (storage, no commit, no
  import of `skill_service`) is shared by `skill_service` and `profile_optimizer_service`. The
  optimizer imports `skill_service` to apply approved changes.
- **Error detail:** `ApprovalRequiredError` takes an optional `recommendation_id` and then adds a
  second detail. The 009 tests still pass unchanged: they check only the first detail.
- **Test of the applied change:** there is no `GET /skills/{id}`, so the test reads the skill
  from the database. The live check read it through `GET /skills`.

## Summary

Deterministic, evidence-only profile recommendations (`rules-1.0`) and the full decision flow:

- **Evaluate:** builds `key_skills` and `headline` suggestions from the user's own skills,
  verification, target role and experience, plus how many scored jobs matched each skill. It
  also lists empty career-profile fields.
- **Decisions:** approve, reject and edit, kept as an append-only history. Edits return the
  suggestion to approval.
- **Approving a Naukri section:** creates an idempotent update-queue item. One item is `queued`
  per local day; later ones wait as `approved`.
- **Verified skills:** a refused change to a verified skill now creates (or reuses) a pending
  `verified_skill` draft, and approving it applies the change. Nothing contacts Naukri.

## Architecture Notes

- The rules (`app/utils/profile_rules.py`) are pure and versioned. A suggestion names only skills
  the user recorded, and the headline names only verified ones.
- **One pending recommendation per section** (per skill for drafts):
  - an identical suggestion changes nothing;
  - a different one supersedes the pending one;
  - one equal to the last approved content is not proposed.
- Expiry is lazy: pending recommendations past `expires_at` turn `expired` at the start of
  evaluate, list, details and decisions.
- Audit metadata holds counts, sections and statuses, never suggestion text. A test checks this.

## Database Changes

Migration `0013_profile_optimizer`, which round-trips down and up and passes `alembic check`:

- `profile_recommendations`, `profile_approvals`, `profile_update_queue`, as documented in
  database.md.
- The queue's status CHECK already holds every Naukri state, so 019 needs no migration for it.

## API Changes

- **New:** `POST /profile-optimizer/evaluate`, `GET /profile-optimizer/recommendations`,
  `GET /profile-optimizer/recommendations/{id}`, and `POST …/{id}/approve`, `…/reject`,
  `…/edit`.
- **Changed:** the 409 `APPROVAL_REQUIRED` from `PATCH /skills/{id}` now carries a second
  detail, `{field: "recommendation_id", message: <id>}`.

## Frontend Changes

- An optimizer screen can list recommendations and show their evidence, confidence, decision
  history and queued update.
- A skill edit that returns 409 `APPROVAL_REQUIRED` can link to the draft named by the
  `recommendation_id` detail.

## Test Results

- `tests/utils/test_profile_rules.py` (7): ranking, caps, verified-only headline, headline
  length, no-target-role.
- `tests/api/test_profile_optimizer.py` (20):
  - auth on every route;
  - the suggestions;
  - missing fields;
  - superseding and unchanged;
  - one queued update per day and the idempotency key;
  - no re-proposal after approval;
  - pending-only decisions (409);
  - edit then approve;
  - edit validation;
  - expiry;
  - list filters;
  - verified-skill drafts (reuse, approve applies, no edit, taken name → 409 leaves it
    pending);
  - no suggestion text in the audit log.
- Full suite: **544 passed** in 47 s. ruff check, ruff format, and `alembic check` are clean.
- **Live check** with uvicorn (127.0.0.1) on a scratch database:
  - evaluate listed the missing fields, then created both suggestions;
  - the first approval was queued and the second waited as approved;
  - approving twice gave 409;
  - the verified-skill PATCH gave 409 with a draft, and approving the draft set proficiency to
    expert with the skill still verified.

## Future Work

- **019:** queue APIs, the browser helper, the real Naukri baseline for `original_content`, and
  promoting waiting `approved` items to `queued` on later days (or the 020 scheduler).
- **015:** LLM-written suggestions and `…/alternative`. `prompt_version` then holds the prompt
  version.
- **017:** Telegram decisions (`decided_by = telegram`).
