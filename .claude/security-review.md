# Security review (task 020)

Scope: the backend as of task 019 (`app/`, `migrations/`, `prompts/`, configuration). Method:
read the security-relevant code paths and grep the whole tree for the patterns below. Each
row says what was checked, where, and the result. Re-run this checklist when an integration
or an endpoint that sends data out is added.

## Findings fixed in 020

| # | Finding | Fix |
|---|---|---|
| 1 | The Telegram bot token is part of the request URL; the client chained the httpx error (`raise ... from exc`), whose request holds that URL, so a traceback logged anywhere upstream could print the token | `raise ... from None` in `app/integrations/telegram/client.py` (httpx's own INFO request log was already raised to WARNING in 017) |
| 2 | `.env.example` did not list the Telegram, GitHub and backup settings, so a user could put the GitHub token in `.env` | Documented, with the token explicitly kept in Windows Credential Manager |

## Checklist

| Area | Check | Result |
|---|---|---|
| Network exposure | API binds to `127.0.0.1` (README / CLAUDE.md commands); CORS limited to configured origins | ✅ |
| Authentication | Argon2 hashes; login rate limit; equal work for unknown users; JWT `HS256` with a fixed `algorithms` list; ≥ 32-char secret required, no default | ✅ (`app/core/security.py`, `auth_service`) |
| Authorization | Every route except `health` and `auth/login` depends on `CurrentUser` (each task's tests assert 401) | ✅ |
| Input validation | Request bodies `extra="forbid"`; lengths bounded; URLs http/https only; board names and repo names pattern-checked before they reach a URL | ✅ |
| SQL injection | ORM only; no raw SQL strings in `app/` (grep `text(`, `exec_driver_sql`) | ✅ |
| SSRF | Outbound hosts are fixed (Greenhouse, Lever, Telegram, GitHub) or set in `.env` by the user (LLM base URLs); no redirects followed by the 016–018 clients | ✅ |
| Secrets | `.env` and `data/` git-ignored; no secret literals in the tree (grep for key prefixes); `SecretStr` for keys; GitHub token only in Credential Manager; tokens never in responses, audit or errors | ✅ (finding 1 fixed) |
| Logging | JSON request log has method, path, status, timing (no bodies, no query values of note); httpx request URLs not logged; audit metadata is ids, counts and codes | ✅ |
| Data leaving the machine | Single gate `sanitize_text`; LLM facts are chosen fields; Telegram digest is counts only, `/pending` previews only profile wording, never memory; GitHub records are chosen fields + `sanitize_text`; salaries, contacts, recruiters, conversations, resumes, screenshots never sent | ✅ (tests in 015, 017, 018) |
| AI output | Structured JSON validated with unsupported-claim checks before storage; scores deterministic | ✅ |
| Sensitive actions | Approval rows for Naukri updates, verified skills, career memory; Telegram/GitHub decisions go through the same service; nothing clicks Save on Naukri, uploads, applies or messages | ✅ (019 state machine) |
| Remote commands | Telegram: configured chat **and** user, not forwarded, ≤ 10 min old, offset-based once-only; GitHub inbox: schema-validated, each decision once | ✅ |
| Concurrency | Queue claims are atomic (`UPDATE ... WHERE status IN`); one collection run at a time; idempotency keys on reminders, sync events, queue items | ✅ |
| Backups | Online backup API, integrity-checked, kept under git-ignored `data/backups/`; restore is manual | ✅ (020) |

## Not covered (future work)

- Dependency vulnerability scanning: no scanner is installed (no new package added in 020).
  When wanted: `uvx pip-audit` (downloads the tool) against `uv.lock`.
- Encryption at rest of `data/career.db` and its backups (relies on the Windows account and
  disk encryption such as BitLocker).
- Exposing the API beyond `127.0.0.1` needs its own reviewed design (PROJECT.md).
