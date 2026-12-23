# Frontend changes: question bank and projects

For the React dashboard. The backend is this repo; live schema at `/openapi.json` (`/docs`).

## Availability

| Part | Backend task | State |
|---|---|---|
| Question bank and revision | 025 | Merged into `main` |
| Projects, resume project import, project questions | 026 | Branch `task/026-projects`, not pushed: run the backend locally |
| Model switching | 027 | Already done in dashboard task 011; nothing to do here |

## Shared rules

- Base URL `<host>/api/v1`, header `Authorization: Bearer <token>`.
- Success: `{success: true, data, message, meta}`. Lists put `{page, page_size, total}` in
  `meta`; `page_size` is at most 100 (default 20).
- Error: `{success: false, error: {code, message, details: [{field, message}]}}`. Branch on
  `code`, never on `message`.
- Unknown body fields are rejected (422). Strings are trimmed.
- **Clear an optional field with `null`, not `""`** (an empty string is a 422).
- PATCH is partial: send only changed fields.

| Status | `code` | UI |
|---|---|---|
| 401 | `NOT_AUTHENTICATED` | Go to login |
| 404 | `NOT_FOUND` | "No longer exists", refresh the list |
| 409 | `CONFLICT` | See each endpoint |
| 422 | `VALIDATION_ERROR` | Show under the field (`details[].field`, e.g. `body.question`) |
| 503 | `PROVIDER_UNAVAILABLE`, `PROVIDER_QUOTA_EXCEEDED` | AI is unavailable; offer retry, keep the user's input |

## Types

```ts
export interface Question {
  id: string;
  question: string;                 // 1-1000 chars
  answer: string | null;            // up to 10,000
  skill: { id: string; name: string; verification_status: string } | null;
  interview_id: string | null;
  project_id: string | null;        // task 026
  box: number;                      // 0-5
  due_on: string;                   // "YYYY-MM-DD", UTC date
  review_count: number;
  forgot_count: number;
  last_reviewed_at: string | null;
  created_at: string;
  updated_at: string;
}

// Body of POST; PATCH takes any subset.
export interface QuestionInput {
  question: string;
  answer?: string | null;
  skill_id?: string | null;         // responses return `skill`, requests take `skill_id`
  interview_id?: string | null;
  project_id?: string | null;       // task 026
}

export interface Project {
  id: string;
  name: string;                     // 1-200, unique ignoring case and spacing
  description: string | null;       // up to 5000, may contain newlines
  role: string | null;              // up to 200
  period: string | null;            // up to 100, free text
  tech_stack: string[];             // up to 30 items of 1-100
  url: string | null;               // must start with http:// or https://
  created_at: string;
  updated_at: string;
}

export type ProjectInput = Pick<Project, "name"> &
  Partial<Pick<Project, "description" | "role" | "period" | "tech_stack" | "url">>;

export interface ProposedQuestion {
  question: string;
  kind: "architecture" | "decision" | "technical" | "challenge" | "behavioral";
  technology: string | null;        // from the project's tech_stack
  hint: string;                     // what a good answer covers; not an answer
}
```

## 1. Question bank

### Endpoints

| Method | Path | Notes |
|---|---|---|
| GET | `/questions` | Query: `due`, `skill_id`, `interview_id`, `project_id`, `q` (≤ 200, question or answer), `sort`, `page`, `page_size` |
| POST | `/questions` | 201. New cards are due today |
| GET | `/questions/{id}` | |
| PATCH | `/questions/{id}` | Keeps the review schedule. `question` cannot be `null` |
| DELETE | `/questions/{id}` | Permanent: confirm first |
| POST | `/questions/{id}/review` | Body `{"result": "knew" \| "forgot"}`; returns the updated question |

`sort`: `due_on` (default), `created_at`, `forgot_count`; prefix `-` for descending.

### Screen: Revise

1. Load `GET /questions?due=true&page_size=100`.
2. Show one question; hide the answer behind "Show answer". `answer` may be `null`: offer "Add
   answer".
3. "Knew it" / "Forgot" calls review. Disable both buttons while the request runs.
4. Advance to the next card. When the batch is used up, fetch **page 1** again (reviewed cards
   leave the due list, so asking for page 2 would skip cards). Empty result = "Done for today".

- 409 on review means the card was already reviewed (double click, second tab): skip to the next.
- "Knew it" returns the card after 1, 3, 7, 14, then 30 days; "Forgot" returns it tomorrow.
  Cards cannot be reviewed before they are due, so show no review buttons outside this screen.
- Nav badge: `GET /questions?due=true&page_size=1`, read `meta.total`.
- `due_on` is a plain date. Do not pass it through `new Date()` for display (it can shift a
  day). The day changes at 00:00 UTC (05:30 IST).

### Screen: Question list and form

- Table: question, skill, due date, times forgotten. Search box (`q`), filters for skill,
  interview, project and due; "most forgotten" is `sort=-forgot_count`.
- Form: question (required), answer, optional skill (`GET /skills`), interview
  (`GET /interviews`), project (`GET /projects`).
- On an interview page, add "Note a question I was asked": opens the form with `interview_id`
  set. The answer can be added later.

## 2. Projects (task 026)

### Endpoints

| Method | Path | Notes |
|---|---|---|
| GET | `/projects` | Newest first. Query: `q` (name or description), `page`, `page_size` |
| POST | `/projects` | 201. 409 if the name already exists |
| GET | `/projects/{id}` | |
| PATCH | `/projects/{id}` | `name` and `tech_stack` cannot be `null`; `tech_stack` replaces the whole list. 409 on a duplicate name |
| DELETE | `/projects/{id}` | Its questions are kept, with `project_id` cleared: say so in the confirm |
| POST | `/career-profile/resume/extract-projects` | Body `{filename?, markdown}` (≤ 100,000 chars). Returns `{projects: ProjectInput[], truncated}` |
| POST | `/projects/{id}/questions/generate` | No body. Returns `{questions: ProposedQuestion[]}` |

**Neither AI endpoint saves anything.** The user picks, then the client creates each one.

### Screens

- **Projects list and form:** name, role, period, tech stack (tag input), description, URL.
- **Import from resume:** same input as the skill import. Show proposals with checkboxes,
  editable before saving. Save each with `POST /projects`; mark a 409 as "already added" and
  continue. If `truncated`, say only part of the resume was read.
- **Project page:** its questions (`GET /questions?project_id={id}`) with "Add question".
- **Generate questions:** disable when there is no description and no tech stack (the API
  returns 409). Show a loading state, then the proposals grouped by `kind` with `hint` and
  checkboxes. Save each chosen one with
  `POST /questions {"question": ..., "project_id": ...}`. Do not save the hint as the answer.
  The list may be empty (everything proposed was already saved).

## Done when

- A question can be added, edited, searched and deleted.
- Revising moves through all due cards, and a double click does not break it.
- A project can be added by hand or from a resume without duplicates.
- Generated questions appear in the project's list only after the user picks them.
