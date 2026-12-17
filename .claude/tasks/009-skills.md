# 009 — Skills and evidence

Status: ✅ Done. Phase P1. Branch `task/009-skills` off `dev`.

## Goal

Store the user's skills and the evidence behind them. A **verified** skill is one backed by
evidence the user supplied. Later features (matching 011, profile optimizer 012, agents 015)
may rely on verified skills and must never invent them. So a verified skill is protected:
its material facts can't change in one call.

## Scope

In:
- Models `skills`, `skill_evidence`; migration `0008`.
- `GET/POST /skills`, `PATCH /skills/{id}`, `POST /skills/{id}/verify`.
- A new error, `APPROVAL_REQUIRED` (409), already listed in api-spec as planned.
- Audit events; a `skills` section in the dashboard overview.

Out:
- `GET /skills/gaps`: task 011.
- **An approval flow for verified-skill changes.** No approval records exist yet; they
  arrive with task 012 (`profile_approvals`) and task 014 (approval pauses). Until then a
  material change to a verified skill is refused with `APPROVAL_REQUIRED`. Task 012 is
  extended to turn the refusal into a draft that waits for a decision (recorded in
  tasks.md).
- A skill detail or evidence list endpoint, and skill delete: not in the endpoint inventory.

## Assumptions

- Skills are the user's own (single user); names are unique, ignoring case and spacing.
- "Verified" means backed by at least one piece of evidence the user submitted, not
  third-party verification.

## Architecture decisions

- **Skill names are unique by key:** `name_key` = `normalise_text(name)`, the same rule as
  companies. A duplicate gets 409 `CONFLICT`.
- **Fields:**
  - `category`: free text ≤ 50, optional ("language", "cloud", …). There's no fixed list yet,
    since none is documented.
  - `proficiency` CHECK `beginner|intermediate|advanced|expert`, nullable.
  - `last_assessed_at`: set when proficiency is set or changed, or evidence is added.
- **`verification_status` CHECK `unverified|verified`.** The spec's `pending` belongs to a
  review step (an agent or approval) that doesn't exist yet. Its task adds it, as for snapshot
  sources and `match_score`.
- **`POST /skills/{id}/verify`** adds a `skill_evidence` row:
  - `source_type` CHECK `certificate|project|work_experience|assessment|publication|other`
  - `source_reference`: optional, ≤ 500, for example a URL or certificate id
  - `evidence_description`: 1–2,000

  It sets `verified_at` on the evidence and marks the skill `verified`. More evidence on an
  already verified skill is allowed: it strengthens the record.
- **Protection of verified skills:** on a verified skill, PATCH of `name` or `proficiency` (the
  material facts) → 409 `APPROVAL_REQUIRED`, naming the fields, and nothing changes.
  - `category` stays editable: it only organises.
  - Setting a field to its current value is not a change.
  - `verification_status` is never patchable; only `verify` sets it.
  - The refused attempt is audited (`skill.change_blocked`, with field names).
- **List with evidence counts:** one query, an outer join to `skill_evidence` grouped by skill.
  - Filters: `q` (name), `category` (exact, case-insensitive), `verification_status`.
  - `sort`: `name`, `updated_at`, `evidence_count`, with `-` for descending; default
    `name`. Paginated.
- **Audit:**
  - `skill.created`
  - `skill.updated` (`{fields}`)
  - `skill.verified` (`{source_type}`)
  - `skill.change_blocked` (`{fields}`)

  Skill names are not personal data, but events stay consistent: ids and field names only.
- **Dashboard:** `skills {total, verified}`.

## Files to create or modify

Create: `app/models/skill.py`, `app/repositories/skills_repository.py`,
`app/services/skill_service.py`, `app/schemas/skills.py`, `app/api/v1/skills.py`,
`migrations/versions/0008_skills.py`, `tests/api/test_skills.py`.

Modify: `app/models/__init__.py`, `app/core/exceptions.py` (`ApprovalRequiredError`),
`app/schemas/common.py` (if needed), `app/api/router.py`,
`app/{schemas/dashboard,services/dashboard_service}.py`,
`.claude/{api-spec,database,tasks}.md`.

## Implementation plan

1. Model, migration 0008, `alembic check`.
2. Repository; service (create, update with protection, verify, search, counts); schemas;
   router; dashboard section.
3. Tests:
   - auth on every route
   - create, and a duplicate by key → 409
   - PATCH on unverified skills (any field; `last_assessed_at` on a proficiency change)
   - verify → verified, with the evidence returned
   - PATCH on a verified skill: `name`/`proficiency` → 409 `APPROVAL_REQUIRED` and unchanged,
     `category` allowed, same value allowed, `verification_status` → 422
   - a refused change is audited
   - list counts, filters, sorts, pagination
   - dashboard section
4. ruff, pytest, a live check; docs and handover.

## Edge cases and security

- A PATCH mixing an allowed field (`category`) with a protected one is refused **entirely**,
  not applied in part.
- Renaming an unverified skill to an existing name (by key) → 409.
- `source_reference` is stored as given. It is not fetched, so there are no network calls.

## Risks

| Risk | Mitigation |
|---|---|
| The user needs to fix a typo in a verified skill before 012 | Documented; 012 adds the approval path; `category` and adding evidence still work |
| Self-attested "verified" overstates certainty | Evidence is stored and countable; matching (011) can weight by evidence |

## Future improvements

- An approval flow for verified-skill changes (012/014); a `pending` status with agent review.
- A skill detail endpoint with its evidence list; skill gaps (011).

## Checklist

- [x] Model, migration 0008, `alembic check`
- [x] Repository, service, schemas, routes, dashboard
- [x] Tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

- None in behaviour.
- **`SkillResponse.build(skill, evidence_count)`** builds responses, because `evidence_count`
  is not a column. Lists count in SQL (one grouped query), PATCH counts with one query, and
  verify uses the loaded evidence.
- **`ApprovalRequiredError`** always carries a field detail: the first refused field, with all
  refused fields in the message.
- **`tasks.md` row 012** now includes the approval path for verified-skill changes.

## Handover

### Summary

Skills can be added, listed with evidence counts and filters, and updated. Submitting evidence
marks a skill verified. A verified skill's name and proficiency can't be changed directly:
such a request is refused with `APPROVAL_REQUIRED`, changes nothing, and is audited. The
dashboard shows total and verified skills.

### Architecture Notes

- **`skill_service`:**
  - `MATERIAL_FIELDS = ("name", "proficiency")`.
  - `update_skill` computes the *real* changes first (sending the same value isn't a change),
    then refuses the whole request if any material field changes on a verified skill. It
    audits the attempt and commits before raising.
  - Name uniqueness uses `normalise_text`, the same rule as company keys.
- **`verify_skill`:** appends evidence, sets `verified` and `last_assessed_at`. It never
  fetches `source_reference`, so there are no network calls.
- **`skills_repository.search`:** returns `(skill, evidence_count)` from one outer-join +
  `GROUP BY` query, sortable by the count.

### Database Changes

Migration `0008_skills`: `skills`, `skill_evidence` (see [database.md](../database.md)).

### API Changes

- `GET/POST /api/v1/skills`, `PATCH /api/v1/skills/{id}`, `POST /api/v1/skills/{id}/verify`.
- Dashboard overview gains `skills {total, verified}`.
- `APPROVAL_REQUIRED` (409) is now in use.

### Frontend Changes

- **Verified skills:** lock the name and proficiency inputs. Show `APPROVAL_REQUIRED`
  as "needs approval (coming with the approval flow)".
- **Adding evidence:** "Add evidence" calls `/verify`; the response includes every piece of
  evidence.
- **Skill list:** sort by `-evidence_count` to show the best-backed skills first.

### Test Results

`uv run pytest -q`: 351 passed (82 s; the test-speed work is on another branch, not merged).
ruff and `alembic check`: clean.

The new tests cover:
- **Create:**
  - auth on every route
  - unverified start, and `last_assessed_at` with a proficiency
  - duplicates by key (3 spellings) → 409
  - 5 invalid creates, including setting the status
- **Unverified skills:** free updates; a rename clash → 409, while a case-only rename of
  itself is allowed.
- **Verify:**
  - verify, then add more evidence
  - 5 invalid evidence inputs
- **Verified skills:**
  - 4 refused material changes, including a mixed request refused entirely, with the skill
    unchanged
  - `category` and unchanged values allowed
  - status not patchable
  - the refused change is audited
- **Other:**
  - 404s and cascade delete
  - 11 list count, filter and sort cases, with literal `%` and `_`
  - pagination and bad parameters
  - the dashboard section

Live check with uvicorn and a scratch database:
- create → `unverified`, 0 evidence
- verify → `verified`, 1 evidence
- proficiency change → 409 `APPROVAL_REQUIRED` on `body.proficiency`
- category change → ok, with proficiency kept
- overview `{"total":1,"verified":1}`

Files:
- `app/models/{__init__,skill}.py`
- `app/core/exceptions.py`
- `app/repositories/skills_repository.py`
- `app/services/{skill_service,dashboard_service}.py`
- `app/schemas/{skills,dashboard}.py`
- `app/api/v1/skills.py`, `app/api/router.py`
- `migrations/versions/0008_skills.py`
- `tests/api/test_skills.py`
- `.claude/{api-spec,database,tasks}.md`

### Future Work

- **Approval path:** for verified-skill changes in 012 (a draft change, then an approve or
  reject decision); a `pending` status if an agent review step is added (015).
- **Endpoints:** a skill detail endpoint with its evidence list; skill gaps in 011.
- **Test speed:** merging the test-speed branch would bring the suite back under 20 s.
