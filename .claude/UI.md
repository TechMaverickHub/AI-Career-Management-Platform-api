# AI Career Management Platform API — UI

**This repo has no UI.** `AI-Career-Management-Platform-api` is the FastAPI backend only (see
[PROJECT.md](PROJECT.md)).

The only UI this repo exposes is FastAPI's **Swagger UI at `/docs`** (schema at
`/openapi.json`). That is the contract every client consumes, so keep it accurate: every
endpoint has typed request and response models, a summary, tags and its error responses.

## Clients (separate repos, not built here)

| Client | Role | Uses |
|---|---|---|
| React frontend | Dashboard, profile, jobs, applications, recruiters, skills, learning, interviews, assistant, approvals, settings | Whole `/api/v1` surface, from the OpenAPI schema |
| Windows browser helper (Playwright) | Fills approved Naukri content, never clicks Save; reports screenshot and state | Approval queue and state endpoints (Phase 5) |
| Telegram bot / GitHub Actions workflows | Reports, approvals, sanitized sync | Notification and synchronisation endpoints (Phase 4) |

The frontend starts after Backend Phase 1 and consumes the OpenAPI schema, so keep it stable.

## Contract the clients depend on

- Base URL `http://127.0.0.1:8000/api/v1`.
- The response envelope `{success, data, message, meta}` and the error envelope
  `{success: false, error: {code, message, details}}` (see [api-spec.md](api-spec.md)).
- `POST /auth/login` → `data.{access_token, token_type, expires_in}`; every other endpoint
  takes `Authorization: Bearer <token>`.
- Pagination in `meta`: `{page, page_size, total}`. Filters, sorting and search are query
  parameters.
- Error codes listed in [api-spec.md](api-spec.md). Clients branch on `error.code`, never on
  `message`.
- CORS allows only the origins in `CORS_ALLOWED_ORIGINS` (the local frontend dev server by
  default).

A task's "Frontend Changes" handover section lists any contract change a client must pick up.
No frontend code is written here.
