# 015a: Match explanation agent

Status: ✅ Done.

Task 015 (specialised agents) is split into five sub-tasks, one per LLM feature (user's
choice): **015a match explanation**, 015b learning roadmap, 015c interview preparation, 015d
optimizer alternative suggestion, 015e recruiter-interaction actions.

## Goal

Fill `job_match_scores.explanation`: a short, plain-language explanation of a job's current
deterministic score, written by the LLM **on request**. The score never changes.

## Scope

- `POST /api/v1/jobs/{id}/explain`: explains the job's current (newest) score and stores the
  explanation on that score row. Called again, it rewrites it.
- An agent module, a versioned prompt, and validation that rejects unsupported claims.
- Each explanation is an agent run (`agent_name` `job_matching`, `workflow_name`
  `match_explanation`), visible in `GET /assistant/runs/{id}`.

Out of scope: explaining during `evaluate` (user chose on request, to save the free quota),
the other 015 sub-tasks, bulk explanation.

## Assumptions

- Job title and company name may be sent to the provider: they are public posting data and
  already go out as assistant context (014a). The job description is not sent (long, and the
  factors already summarise it).
- The factor scores, band, stretch flag, matched/missing skill names and uncertainty codes
  (`profile_salary_missing` etc.) are sent. No salary amount exists on the score row.

## Architecture decisions

- **Not a LangGraph graph.** One validated LLM call has no branching; a graph adds nothing.
  The agent is a plain function in `app/agents/match_explainer.py` (output model + prompt
  call). The run bookkeeping (tracing off, fail the run on errors, `run_id` in the error)
  moves from `run_assistant` into a shared `run_agent(session, run, step)` so both
  workflows use it (no duplicated failure handling).
- **Orchestration in the service:** `job_matching_service.explain_job` loads the job, requires
  a current score (409 `CONFLICT` "evaluate the job first"), starts and commits the run,
  calls the agent through `run_agent`, writes the explanation, audits `job.explained`
  (metadata: score id, provider, model; never the text), completes the run, commits.
- **Unsupported-claim validation** (`ExplanationOutput {explanation, matched_skills_cited,
  missing_skills_cited}`, `extra="forbid"`):
  - `explanation` 1–1500 characters after whitespace normalisation;
  - cited matched skills ⊆ the score's matched skills, cited missing ⊆ missing skills
    (case-insensitive), and each cited skill appears in the explanation text;
  - every number in the explanation must be one of the numbers in the facts sent (so the LLM
    can't state a different score, percentage or year count).
  An invalid reply is retried/falls back by `llm_service` like any other.
- Response: `{run_id, score: MatchScoreResponse}` (the score now carries `explanation`);
  `meta` stays for pagination only.

## Edge cases

- Unknown job → 404. Job never evaluated → 409 `CONFLICT` (field `job_id`).
- No skills at all (both lists empty) → explanation may cite nothing; still valid.
- Provider unavailable / quota → 503 with `run_id` detail; the run is `failed`; the score row
  keeps its previous explanation.
- Re-evaluating later creates a new score row with a null explanation (explanations belong to
  the score they explain).

## Security

- Facts pass through `Prompt.render` (sanitized). No salary, no profile contact data, no
  description.
- Audit rows (both `audit_events` and `agent_audit_logs`) hold ids, provider, model and
  validation results only.

## Tradeoffs

- Numbers check may reject a harmless number ("top 3 skills"); a rejected reply is retried,
  and the prompt says to use only the numbers given.

## Files to modify

- New: `app/agents/match_explainer.py`, `prompts/match_explanation/v1.md`,
  `tests/agents/test_match_explainer.py`, `tests/api/test_job_explanation.py`.
- Modified: `app/agents/runner.py` (shared `run_agent`), `app/services/job_matching_service.py`,
  `app/schemas/job_matching.py`, `app/api/v1/jobs.py`, docs.

## Plan

1. Shared `run_agent` in the runner; `run_assistant` uses it.
2. Agent module and prompt.
3. Service `explain_job`, schema, route.
4. Tests: validation (cited skills, numbers, length, extra fields), API (409 before evaluate,
   404, success stores text and leaves scores unchanged, run audit, provider failure keeps the
   previous explanation, audit has no text, auth).
5. ruff, pytest, live check, docs, handover.

## Risks

- Small models may struggle with the numbers rule → retries cost quota. Mitigated by the
  prompt listing the allowed numbers explicitly.

## Future improvements

- Explain automatically for strong matches in the daily report (P5), within quota.

## Checklist

- [x] Shared runner
- [x] Agent and prompt
- [x] Service, schema, route
- [x] Tests, ruff, pytest
- [x] Live check
- [x] Docs and handover

## Implementation decisions and deviations

- **`run_agent` lives in `app/agents/execution.py`**, not `runner.py` as planned. `runner.py`
  imports the assistant graph, whose nodes import many services, and
  `job_matching_service` importing it would risk an import cycle
  (`profile_optimizer_service` already imports `job_matching_service`). `runner.py` now
  only wires the graph into `run_agent`; its log message became "agent run failed".
- **Step audit added:** the run logs `step.explain` (input reference = the score, validation
  result, counts of cited skills) before `run.completed`, matching the assistant's per-node
  audit. Found during the live check, where a run showed only its end event.
- **Number check is against the sanitized facts**, i.e. what the provider actually saw.

## Summary

`POST /jobs/{id}/explain` asks the LLM to explain the job's current deterministic score in
2–5 sentences and stores it on that score row. Validation rejects unsupported claims: cited
skills must be the score's matched/missing skills, on the right side and named in the text,
and every number must come from the facts sent, so the LLM cannot state a different score.
Each explanation is an audited agent run. The score itself is never touched.

## Architecture Notes

- No LangGraph graph for a single validated call; a plain agent function plus the shared
  `run_agent` (tracing off, failure → failed run + `run_id` detail).
- Service orchestrates: requires a score (409), commits the run before the LLM call, writes the
  text and audits only after a valid reply, so a failure leaves the previous explanation.
- Facts: title, company, overall score, band, stretch, factors, skill names, uncertainty
  codes. No description, no salary (none is stored on the score anyway).

## Database Changes

None (`job_match_scores.explanation` existed since 011).

## API Changes

- New: `POST /api/v1/jobs/{id}/explain` → `{run_id, score}`; 404, 409, 503.
- `POST /jobs/{id}/evaluate` description: explanation is null until explained.

## Frontend Changes

An "Explain" button on a scored job calls the endpoint and shows `score.explanation`; a 409
means "evaluate first"; a 503 shows the provider message and keeps the old text.

## Test Results

- `tests/agents/test_match_explainer.py`: accepts a supported explanation (whitespace
  normalised, case-insensitive skills); rejects invented skills, skills on the wrong side,
  cited-but-unnamed skills, numbers not in the facts (a different score, a year count),
  empty/too long text, extra fields.
- `tests/api/test_job_explanation.py`: auth; 404 and 409 (no LLM call without a score);
  stored with the score unchanged and no salary/description sent; audited run and
  `job.explained` without text; an invented claim retried then accepted; quota failure →
  503 with a failed run and the previous explanation kept; re-evaluation starts null.
- Full suite **676 passed**; ruff check/format and `alembic check` clean.
- **Live check** (127.0.0.1, scratch DB, `GROQ_API_KEY` cleared, Ollama off): unscored 409,
  unknown 404, evaluate 201, explain 503 `PROVIDER_UNAVAILABLE` with a failed
  `job_matching/match_explanation` run, explanation still null, route in OpenAPI.
- Not verified: a real provider's explanation.

## Future Work

- Explain strong matches automatically in the daily report (P5), within quota.
- 015b–015e: roadmap, interview preparation, optimizer alternative, recruiter actions.
