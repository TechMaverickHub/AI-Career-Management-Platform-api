# 015c: Interview preparation agent

Status: ✅ Done.

## Goal

Generate preparation material for one interview on request, store it, and read it again
without another LLM call.

## Scope

- `POST /interviews/{id}/prepare` (**201**): generates and stores preparation; newest is
  current. Each call generates a new one.
- `GET /interviews/{id}/preparation`: the newest stored preparation (404 if none).

Out of scope: mock-interview chat, feedback analysis, scheduling reminders (010c exists).

## Decisions from the user

- Input includes the linked job's **description** (sanitized, capped at 4,000 characters).
- Preparation is **stored** with a GET.

## What is sent (and what never is)

Sent: interview type and round, application role, company name, the user's skill names
(with verified flag), target roles, and, when the application has a job, its title,
description (capped) and the current score's matched/missing skills.

Never sent: interview feedback, strengths, weaknesses, next actions, application notes, resume
version, recruiter data (user notes may name interviewers or carry private conversations).

## Architecture decisions

- **Agent** `app/agents/interview_coach.py`: one validated call through `run_agent`
  (agent `interview`, workflow `preparation`), like 015a/015b.
- **Output** `PreparationOutput`, `extra="forbid"`:
  - `focus_areas` 1–6 `{topic (1–100), reason (1–300), skill (str|null)}`;
  - `questions` 3–10 `{question (1–300), kind: technical|behavioral|situational|company|other,
    tips (1–500)}`;
  - `questions_to_ask` 0–5 strings (1–200).
  Unsupported-claim check: a focus area's `skill` must be one of the user's skills or the
  job's matched/missing skills (stored in that spelling); no repeated questions.
- **Model** `interview_preparations`: `id`, `interview_id FK interviews CASCADE` (indexed),
  `content JSON` (the validated output), `agent_run_id FK agent_runs SET NULL`, `created_at`.
- **Service** `interview_prep_service`: `prepare` (load interview, build facts, start and
  commit run, call agent, store, step audit, complete, audit `interview.prepared`
  `{interview_id, preparation_id, run_id}`), `latest`.

## Edge cases

- Unknown interview → 404 (no run). No job linked → facts without job fields.
- Description longer than 4,000 characters → cut at 4,000 (before sanitization; sanitization
  may shorten it further).
- Provider failure → 503 with `run_id`; the previous preparation stays current.

## Security

- Facts pass through `Prompt.render` (sanitized: emails, phones, URLs masked).
- Audits hold ids only.

## Tradeoffs

- Keeping every generation (not overwriting) costs little and keeps history; GET returns
  the newest.

## Files to modify

New: `app/models/interview_preparation.py`, migration `0018_interview_preparations`,
`app/repositories/interview_preparation_repository.py`, `app/agents/interview_coach.py`,
`prompts/interview_preparation/v1.md`, `app/services/interview_prep_service.py`, tests.
Modified: `app/schemas/interviews.py`, `app/api/v1/interviews.py`, `app/models/__init__.py`,
docs.

## Checklist

- [x] Model and migration
- [x] Agent and prompt
- [x] Service, schemas, routes
- [x] Tests, ruff, pytest, alembic check
- [x] Live check
- [x] Docs and handover

## Implementation decisions and deviations

- Questions to the user were answered with the recommended options: include the job
  description, store with a GET.
- From here on the user asked to implement the remaining tasks unattended with the
  recommended choices; this task was committed on its own branch without a separate request.
- No deviations from the plan.

## Summary

`POST /interviews/{id}/prepare` generates focus areas, 3–10 likely questions with answer tips
and up to 5 questions to ask, from the interview type/round, role, company, the user's skills
and target roles and the linked job (title, capped sanitized description, matched/missing
skills). Interview and application notes never leave the machine. The result is stored and
read back with `GET /interviews/{id}/preparation`.

## Architecture Notes

- One validated call through the shared `run_agent` (agent `interview`, workflow
  `preparation`).
- Unsupported-claim check: a focus area may name only a skill from the facts; questions may
  not repeat. The prompt forbids inventing experience.

## Database Changes

Migration `0018_interview_preparations`: the `interview_preparations` table. Round-trips and
passes `alembic check`.

## API Changes

New: `POST /interviews/{id}/prepare` (201), `GET /interviews/{id}/preparation`.

## Frontend Changes

An interview's page gets "Prepare" (shows the result; 503 shows the provider message) and
loads the stored preparation with the GET (404 → show the button only).

## Test Results

- `tests/agents/test_interview_coach.py`: grounded output accepted (facts' spelling, trimmed);
  unknown skills, too few/many items, repeated questions, bad kinds, blank or extra fields
  rejected.
- `tests/api/test_interview_preparation.py`: auth; unknown interview 404 with no LLM call;
  generated, stored and read back; description sent but sanitized; interview feedback,
  strengths and application notes never sent; works without a job; unknown skill retried;
  audited run and `interview.prepared`; failure keeps the previous preparation.
- Full suite **716 passed**; ruff check/format and `alembic check` clean.
- **Live check** (127.0.0.1, scratch DB, `GROQ_API_KEY` cleared, Ollama off): preparation 404,
  prepare 503 with a failed `interview/preparation` run, unknown interview 404, both routes in
  OpenAPI.
- Not verified: a real provider's output.

## Future Work

- Use past interview outcomes (aggregated, without notes) to tailor later rounds.
