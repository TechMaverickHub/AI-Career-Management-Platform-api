# 011 — Deterministic job matching

Status: ✅ Done. Phase P2. Branch `task/011-job-matching` off `dev`.

## Goal

Score how well a job fits the user, deterministically and explainably. The score comes from
documented factors and weights stored with a model version (PROJECT.md goal 2; architecture,
"Job matching"). The LLM never scores; it writes explanations in a later task.

## Scope

In:
- Model `job_match_scores`, migration `0012`. Each evaluation is a new row (history); the
  latest per job is the job's score.
- A pure scoring module, `app/utils/scoring.py`, and a skill vocabulary,
  `app/utils/skill_vocabulary.py`.
- `POST /jobs/{id}/evaluate`.
- `GET /jobs` gains `match_score` per item and a `min_score` filter; `GET /jobs/{id}` gains
  `latest_match`.
- An audit event.

Out:
- The LLM explanation: the agent tasks 013–015. `explanation` stays null.
- Batch evaluation and re-scoring on profile change: an evaluate-all command belongs with the
  scheduler (020).
- Application `match_score` (database.md said 011). An application shows its job, and the job
  carries the score. Recorded as a deviation.
- Weights from settings: changing weights means a new model version, so they are a versioned
  constant. "Configurable" is met by changing one constant and bumping the version.

## Inputs (all already stored)

- **Profile:** `target_roles`, `experience_years`, `preferred_locations`, `expected_salary`
  (₹/year, private).
- **Skills:** names, as keys.
- **Job:** `title`, `description`, `location`, `experience_min/max`,
  `salary_min/max` + `salary_type`.
- **Company:** `credibility_status`, `watchlist_status`.

## Scoring model `1.0`

Each factor is 0–100. `overall = Σ factor × weight% / 100`, rounded half up, with weights
technical 35, experience 20, role 15, location 10, salary 10, company 10 (whole percentages,
so the sum is exact integer arithmetic). Factor scores also round half up. A factor without the data
to judge it scores a neutral **50** and adds an `uncertainty` entry `{factor, reason}`, so
missing data neither rewards nor punishes and is visible (architecture: "handled explicitly").

| Factor | Rule |
|---|---|
| technical_fit | Skills in the JD = vocabulary terms + the user's own skill names, found as whole terms (case-insensitive; `C++`, `Node.js` handled). `matched` = the user's skills found; `missing` = vocabulary terms found that the user lacks. Score = 100 × matched / (matched + missing). None found → 50, `no_skills_detected` |
| experience_fit | Inside `[min, max]` → 100. Under `min` → 100 − 25 per year short (floor 0). Over `max` → 100 − 10 per year over (floor 50: overqualified, not unfit). An open-ended side counts as met. No profile years → 50, `profile_experience_missing`; no job range → 50, `job_experience_missing` |
| role_relevance | For each target role: the share of its words in the job title; best role wins. Words compared after `normalise_text`, with stop words (`and`, `of`, `the`, `-`) dropped. No target roles → 50, `profile_roles_missing` |
| location_fit | Any preferred location contained in the job location, or the reverse → 100. "remote" in the job location and in the preferences → 100. Else 0. No job location → 50, `job_location_missing`; no preferences → 50, `profile_locations_missing` |
| salary_fit | Job pay as annual (monthly × 12); uses `salary_max`, else `salary_min`. ≥ expected → 100; else 100 × pay / expected. Missing on either side → 50 with `job_salary_missing` or `profile_salary_missing` |
| company_quality | `verified` 100, `unknown` 50 with `company_unverified`, `suspicious` 0. Watchlist `excluded` → 0 |

- **Bands** (from `overall`): ≥ 80 `strong`, 60–79 `suitable`, < 60 `secondary`.
- **Stretch:** `is_stretch` is true when the user is 1–3 years under `experience_min`, a role
  worth trying but above their level.

## Architecture decisions

- **`app/utils/scoring.py`:** pure functions over a frozen `MatchInput`, with no database. The
  factors are registered in one `FACTORS` mapping with `SCORING_MODEL = ScoringModel(version,
  weights)` (coding standards: Open/closed). A new factor is a new function, an entry in the
  mapping, and a new version.
- **`job_matching_service.evaluate_job`:**
  - Builds `MatchInput` from the job, its company, the profile (without creating it: `find_profile`)
    and all skills.
  - Scores, stores, audits `job.evaluated` (`{overall_score, band, scoring_model_version}`),
    and commits.
  - Salary is used in memory and stored only as `salary_fit`, never as an amount or in the audit.
- **Storage:** history rows. `Job.match_scores` (newest first, `selectin`) supplies
  `match_score` and `latest_match`.
  - `min_score` filters on a correlated "latest overall score" subquery.
  - Jobs with no score are excluded when `min_score` is given.
- **Response:**
  - `{id, job_id, overall_score, band, is_stretch, technical_fit, experience_fit,
    role_relevance, location_fit, salary_fit, company_quality, matched_skills, missing_skills,
    uncertainty[{factor, reason}], explanation, scoring_model_version, evaluated_at}`.
  - `band` is computed from `overall_score`; `is_stretch` is stored.
- **Status code:** `POST /evaluate` returns 201, since it creates a score record.

## Files

Create: `app/models/job_match.py`, `app/utils/{scoring,skill_vocabulary}.py`,
`app/repositories/job_matches_repository.py`, `app/services/job_matching_service.py`,
`app/schemas/job_matching.py`, `migrations/versions/0012_job_match_scores.py`,
`tests/utils/test_scoring.py`, `tests/api/test_job_matching.py`.

Modify: `app/models/{__init__,job}.py`, `app/repositories/{jobs_repository,skills_repository}.py`,
`app/services/{job_service,skill_service}.py`, `app/schemas/jobs.py`, `app/api/v1/jobs.py`,
docs.

## Edge cases and security

- Skill terms with regex characters (`C++`, `.NET`, `C#`) are escaped. A whole-term match stops
  `java` matching in `javascript`, and `go` is left out of the vocabulary (it's an ordinary
  English word).
- `expected_salary = 0` is treated as no expectation (avoids dividing by zero) → 100.
- A job with no description is impossible: import requires one.
- Salary stays local; scores are not private.

## Risks

| Risk | Mitigation |
|---|---|
| The vocabulary misses a skill, so `missing_skills` is incomplete | The vocabulary is versioned with the model; the user's own skills always count; extend it in later versions |
| Factor rules feel arbitrary | Each rule is in this table and in the docstring, tested factor by factor, and the model version is stored on every score |

## Future improvements

- The LLM explanation (015); evaluate-all on a schedule (020); application `match_score`
  through the job.
- A `-match_score` sort; dashboard match bands.

## Checklist

- [x] Model, migration 0012, `alembic check`
- [x] Scoring module and vocabulary, with unit tests per factor
- [x] Service, schemas, routes, job list and details integration
- [x] API tests
- [x] Live check
- [x] ruff and pytest pass
- [x] Docs and handover updated

## Deviations from the plan

1. **`GET /jobs/recommendations` is built here.** The api-spec lists it under 011 and the plan
   missed it. It shows open jobs (`new` or `active`) with a latest score of 60 or more, best
   first, using two small additions to the job search:
   - a `match_score` sort, also on `GET /jobs`, with unscored jobs last
   - a `statuses` filter

   The "daily" report built on it is P4 (cloud workflows).
2. **Rounding:**
   - **Half up:** the live check scored 62.5, which Python's `round` reports as 62. Scoring now
     rounds halves up everywhere (`round_half_up`).
   - **Integer weights:** 0.35 can't be stored exactly as a float, so an exact .5 could land on
     62.4999… and round down. Weights are now whole percentages and the overall score is
     `(Σ factor × weight + 50) // 100`.
   - **Test:** a unit test runs the exact live case and expects 63.
3. **Exact case for ordinary words:** "REST", "React", "Rust" and "Spark" match only with that
   case, so "the rest of the team" and "react quickly" are not skills. The bare "Node" alias was
   dropped. The live JD containing both phrases confirmed neither matched.
4. **Score cascade fix:** `Job.match_scores` uses `cascade="all, delete-orphan"` and
   `passive_deletes=True`. With `passive_deletes` alone, deleting a job through the ORM tried to
   null `job_id` on its loaded scores (NOT NULL failure); a test found it.
5. **Remote preferences:** the planned special case is unneeded: "Remote" in the preferences
   is contained in "Remote (India)".
6. **Application `match_score`:** not added (see Scope). database.md now says the score lives
   on the job.

## Handover

### Summary

Jobs can be scored deterministically against the profile and skills:
- **Six factors and the overall score:** six factor scores (0–100) and an overall score from
  documented weights.
- **Labels:** a band (strong, suitable or secondary) and a stretch label.
- **Skills:** the skills found in the JD, split into those the user has and those they lack.
- **Missing data:** a list of what couldn't be judged (neutral 50, never hidden).

Scores are stored with model version `1.0` and kept as history. Jobs show their latest score,
can be filtered (`min_score`) and sorted by it, and `GET /jobs/recommendations` lists open jobs
at 60 or more. No LLM is involved; `explanation` stays null.

### Architecture Notes

- **`app/utils/scoring.py`:** pure, with no database. The factors are registered in `FACTORS`,
  and the weights and version live in `SCORING_MODEL`. Every rule has a docstring and the table
  above.
- **`app/utils/skill_vocabulary.py`:** 55 skills with aliases, whole-term matching. The user's
  own skills always count. Changing the vocabulary changes scores, so bump the model version
  with it.
- **`job_matching_service.evaluate_job`:**
  - Reads the job, its company, the profile (`find_profile`, which never creates it) and all
    skill names.
  - Scores, stores, audits `job.evaluated` (score, band, version), and commits.
  - The expected salary is used only in memory.
- **`jobs_repository`:** filters and sorts on a correlated "latest overall score" subquery.
  `Job.match_scores` (newest first, `selectin`) feeds `match_score` and `latest_match`.

### Database Changes

Migration `0012_job_match_scores` (see [database.md](../database.md)).

### API Changes

- `POST /jobs/{id}/evaluate` (201) and `GET /jobs/recommendations`.
- `GET /jobs` gains `match_score` on each item, the `min_score` filter, and the `match_score` sort.
- `GET /jobs/{id}` gains `match_score` and `latest_match`.

### Frontend Changes

- **Job list:** show `match_score`, with a "Recommended" view from `/jobs/recommendations`.
- **Job details:**
  - "Evaluate" calls `POST …/evaluate`.
  - Show `band`, `is_stretch` ("stretch"), the six factor bars and the skills it names.
  - List `uncertainty` as "not judged: …", so a neutral 50 is never read as a real 50.
- **Freshness:** scores don't update by themselves after a profile or skill change. Show
  `evaluated_at` and offer "re-evaluate".

### Test Results

`uv run pytest -q`: 517 passed (52 s). ruff and `alembic check`: clean.

The new tests cover:
- **`tests/utils/test_scoring.py`:**
  - whole-term matching, including `C++`, `C#`, `Node.js`, Java vs JavaScript, SQL vs
    PostgreSQL, and REST and React as ordinary words
  - aliases, and the user's own spelling
  - every factor's rule and its missing-data case
  - weights sum to 100 and cover every factor
  - the weighted total, the exact .5 case, stretch and bands
- **`tests/api/test_job_matching.py`:**
  - auth and 404
  - a full evaluation with every factor
  - missing data shows as uncertainty
  - evaluating doesn't create the profile
  - stretch
  - history, with the newest score current
  - unscored jobs show no score
  - `min_score`; recommendations (open, ≥ 60, best first); `match_score` sort, unscored last
  - the audit holds no salary
  - scores are deleted with their job

Live check with uvicorn and a scratch database:
- **Setup:** a profile (3 years, AI Engineer, Pune or Remote, ₹24 L) and skills (Python,
  FastAPI, LangGraph).
- **Job:** "GenAI Engineer", remote, 4–7 years, ₹1.5 L a month; the JD also says "the rest of
  the team" and "react quickly".
- **Factors:** technical 50 (3 of 6), experience 75, role 50, location 100, salary 75, company 50
  (company unverified, reported as uncertainty).
- **Skills:** matched FastAPI, LangGraph and Python; missing AWS, Docker and Kubernetes. Neither
  "rest" nor "react" counted.
- **Overall:** stretch true, band `suitable`.
- **Rounding:** the overall was 62 then, from round-half-to-even on 62.5. After the rounding
  fix, the same inputs score 63 (unit test).
- **List and details:** `min_score=50` and the job details showed the stored score.

Files:
- `app/models/{__init__,job,job_match}.py`
- `app/utils/{scoring,skill_vocabulary}.py`
- `app/repositories/{job_matches_repository,jobs_repository,skills_repository}.py`
- `app/services/{job_matching_service,job_service,skill_service}.py`
- `app/schemas/{job_matching,jobs}.py`
- `app/api/v1/jobs.py`
- `migrations/versions/0012_job_match_scores.py`
- `tests/utils/test_scoring.py`, `tests/api/test_job_matching.py`
- `.claude/{api-spec,database,tasks}.md`

### Future Work

- **Explanation:** the LLM explanation (015, recorded on row 015).
- **Re-scoring:** evaluate-all, or re-evaluate after profile and skill changes, on a schedule
  (020).
- **Applications:** show the job's `match_score` on applications.
- **Role matching:** compare words more loosely, so "GenAI" counts as "AI" (role relevance was
  50 in the live check).
- **Skill weighting:** weight verified skills above unverified ones (would be model 1.1).
- **Dashboard:** counts per match band on the dashboard.
