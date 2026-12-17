# 018: GitHub synchronisation

Status: ✅ Done.

## Goal

Exchange sanitized records with a private GitHub repository the user owns, so cloud
workflows (GitHub Actions) can work from them, and bring approval decisions made in the cloud
back. Every operation is a sync event with an idempotency key; conflicts are recorded and
resolved explicitly.

## Choices (user away; recommended defaults, recorded for review)

- **GitHub REST API, repository contents endpoints** (official, documented):
  `GET /repos/{owner}/{repo}/contents/{path}?ref={branch}` (returns `sha` and base64
  `content`; 404 if missing) and `PUT /repos/{owner}/{repo}/contents/{path}` with
  `{message, content (base64), branch, sha?}` (`sha` required to replace a file; a stale `sha`
  is refused with 409). Headers: `Authorization: Bearer`, `Accept: application/vnd.github+json`,
  `X-GitHub-Api-Version: 2022-11-28`.
- **Token in Windows Credential Manager**, as architecture.md and PROJECT.md require: a
  generic credential (default target `ai-career-platform/github`, e.g. created with
  `cmdkey /generic:ai-career-platform/github /user:token /pass:<token>`), read with the
  Win32 `CredReadW` through `ctypes` (standard library: no new package). A fine-grained
  token with "Contents: read and write" on the one repository is enough.
- **Configuration in `.env`**: `GITHUB_SYNC_REPO` (`owner/name`), `GITHUB_SYNC_BRANCH`
  (default `main`), `GITHUB_TOKEN_CREDENTIAL` (target name). Repo set and token found →
  configured; otherwise 409.
- **Pushed (sanitized by choosing fields, and every string through `sanitize_text`)**:
  - `sync/profile.json`: `build_snapshot_content` (no salary).
  - `sync/skills.json`: name, category, proficiency, verification status (no evidence).
  - `sync/update_queue.json`: approved Naukri updates waiting (`id`, `section`,
    `approved_content`, `status`, `queued_at`) for the cloud "publish the queue" workflow.
  Never: contact details, recruiters, applications, notes, conversations, memory, resumes,
  screenshots, salaries.
- **Pulled**: `sync/inbox/decisions.json`,
  `{"decisions": [{"recommendation_id", "decision": "approved"|"rejected"}]}` (e.g. written by
  a cloud workflow from a Telegram approval). Each decision is applied once through the
  approval service with `decided_by = "github"` (added to the CHECK); one that can no longer
  apply (not pending, unknown) is recorded `failed` with the error code.
- **Idempotency**: push key `push:{path}:{sha256(content)}` (unchanged content is not pushed
  again); pull key `pull:{recommendation_id}:{decision}`.
- **Conflicts (push)**: the remote file's `sha` is compared with the one this app last wrote.
  If someone else changed the file, the push is not made and a `conflict` event keeps
  `{path, remote_sha}`. `POST sync/resolve-conflict` `{event_id, resolution}`:
  `keep_local` overwrites the remote file (with its current `sha`); `keep_remote` leaves it
  and marks the event resolved (a later local change pushes again).

## Architecture

- `app/integrations/github/`: `credentials.py` (`read_generic_credential`, None when missing
  or not on Windows), `client.py` (`GitHubClient.get_file/put_file`, `RemoteFile`,
  `GitHubError(kind)`, `GitHubGateway` protocol, `GitHubLink`, `build_github`).
- `app/models/sync.py`: `SyncEvent` as in database.md plus `path` and `remote_sha`;
  `sync_state` (one row: `last_push_at`, `last_pull_at`, per-path last written sha in JSON).
- `sync_service` (push, pull, status, queue, resolve); `sync_records` builds the sanitized
  documents. Routes in `app/api/v1/sync.py`; CLI `github-sync` (push then pull) for task 020.
- Errors: 409 not configured, 502 `INTEGRATION_ERROR` (`github`, kind), 404, 409 resolving a
  non-conflict.

## Edge cases

- A missing remote file is created (no `sha`).
- One file failing does not stop the others (`failed` event with the kind).
- A pulled decisions file that does not match the schema → 502 `malformed`, nothing applied.

## Security

- The token never reaches logs, responses, the database or the audit (httpx request URLs
  hold no token here; headers are not logged). Audit metadata: counts and paths only.

## Checklist

- [x] Credential reader, client, error translation
- [x] Settings, models, migration (incl. `decided_by` CHECK)
- [x] Records, sync service (push/pull/conflicts/resolve), routes, CLI
- [x] Tests, ruff, pytest, alembic check
- [x] Live check (not configured)
- [x] Docs and handover

## Deviations

- `sync_events.entity_id` is `VARCHAR(200)` (a path, not only an id) and a `sync_state` row
  was added for the last-written shas: without them conflicts cannot be detected.
- `profile_approvals.decided_by` CHECK gains `github`; the downgrade rewrites those rows to
  `api` before restoring the old CHECK.
- `profile_optimizer_repository.updates_with_status` added for the queue document.

## Handover

### Summary

Sanitized profile, skills and approved-update-queue records are pushed to a private GitHub
repository only when they change, never over a file someone else edited (a conflict to
resolve instead); approval decisions written to the repository's inbox are pulled and applied
once each.

### Architecture Notes

- `app/integrations/github/credentials.py`: `CredReadW`/`CredFree` through ctypes (no new
  package); None if missing or not Windows.
- `app/integrations/github/client.py`: `GitHubClient` (contents API, token in the
  Authorization header only, fixed error text), `GitHubGateway` protocol, `GitHubLink`,
  `build_github(settings, read_token)` (repo validated against `owner/name`).
- `app/services/sync_records.py`: the documents (`DOCUMENTS` table, add an entry for a new
  record type), field choice plus recursive `sanitize_text`, deterministic serialisation.
- `app/services/sync_service.py`: push per file (commit per file, one failure does not stop
  the others; 502 only when every file failed), pull with the event committed before the
  decision so a failed decision still leaves its record, conflict resolution.
- Tests use `tests.fakes.FakeGitHub` (sha-checked writes like GitHub).

### Database Changes

Migration `0022_sync_events`: tables `sync_events`, `sync_state`; `decided_by` CHECK change
(hand-written). Round-trip tested; `alembic check` clean.

### API Changes

`POST sync/github/push`, `POST sync/github/pull`, `GET sync/status`, `GET sync/queue`,
`POST sync/resolve-conflict`.

### Frontend Changes

A sync page: status, push/pull buttons, the queue with conflict resolution
(`keep_local`/`keep_remote`); handle 409 (not configured) and 502 `INTEGRATION_ERROR`.
`decided_by` may now be `github`.

### Test Results

- `tests/integrations/test_github_client.py` (14): URLs, headers, base64 bodies with and
  without sha, 404 as missing, error kinds without the token, malformed replies, connection
  failure, configuration rules, credential decoding, missing Windows credential → None.
- `tests/api/test_github_sync.py` (20): auth, not configured, sanitized push (no salaries,
  contacts or evidence; masked goals), no re-push of unchanged content, conflicts when the
  remote changed or was never written by the app, keep_local / keep_remote, resolve errors,
  failures recorded and retried with 502, pull applies once with `decided_by=github`,
  unknown and no-longer-pending decisions fail, malformed inbox applies nothing, no inbox.
- `tests/core/test_cli.py`: `github-sync` refuses without configuration.
- Full suite 863 passed; ruff clean; migration round-trip with the CHECK verified;
  `alembic check` clean.
- Live (uvicorn, scratch DB at 0022, not configured, no outbound call): status, push/pull
  409, empty queue, resolve unknown 404; CLI exits 1 with a message.

### Future Work

- The GitHub Actions workflows that consume these files (daily report, publish queue) live
  outside this repository.
- Schedule `github-sync` every 30 minutes (task 020).
- Reread the token without a restart if it is added after startup.
