# 013 — LLM provider layer, structured output validation, settings

Status: ✅ Done. Phase P3. Branch `task/013-llm-providers` off `dev`.

## Goal

A replaceable, free-tier-only LLM layer that later agents (014, 015) call:
- versioned prompts;
- sanitized inputs;
- structured JSON output validated with Pydantic;
- bounded retries and a free fallback provider;
- an audit record for every call, without prompt text;
- a translation of provider failures into `PROVIDER_UNAVAILABLE` / `PROVIDER_QUOTA_EXCEEDED`.

Plus `GET/PATCH /settings` for the provider choices and `GET /settings/providers` for live
provider status.

## Decisions taken with the user (2026-12-15)

- **Providers: Groq primary, Ollama fallback.** Research (official pages, 2026-12-15):
  - **Groq** (free plan):
    - "does not retain customer data for inference requests" by default; up to 30 days of
      logs for abuse and reliability only, opt-out in Data Controls.
    - Strict JSON-schema output on `openai/gpt-oss-20b` / `120b`.
    - About 10 requests/min and 100 requests/day.
    - 429 when a limit is hit.
    - OpenAI-compatible at `https://api.groq.com/openai/v1`.
  - **Ollama:** local, so nothing leaves the machine and there is no quota. It has an
    OpenAI-compatible `/v1/chat/completions` with `response_format`, and listens on
    `localhost:11434` by default.
  - **Rejected:**
    - Gemini free tier: Google uses free-tier prompts and answers to improve products, and
      humans may review them; that conflicts with the privacy rules.
    - Cerebras: only a 30-day trial credit, no permanent free tier.
- **Editable settings: provider choices only.** Which provider is primary, whether the fallback
  is used, and the model per provider. Keys stay in `.env`. Other settings arrive with the tasks
  that need them.

## Scope

In:
- **Interface and adapter:** `app/integrations/llm/`:
  - the `LLMProvider` interface (`generate`, `health_check`, `configured`);
  - one OpenAI-compatible httpx adapter;
  - a provider registry (Groq, Ollama);
  - adapter-level errors;
  - the prompt loader.
- **Prompts:** the `prompts/` folder with its format README. The first real prompts arrive with
  their agents (015).
- **`llm_service.generate_structured`:**
  - load the prompt, sanitize the variables, call the primary;
  - validate the output;
  - retry once on a malformed reply and once on a transient failure;
  - fall back to the other provider when allowed;
  - audit every attempt.
- **Settings:** an `app_settings` table (a single row created on first read) and
  `settings_service`; `GET/PATCH /settings`, `GET /settings/providers`.
- **Dashboard health:** gains `providers` (configured or not; no network).
- **New `.env` variables:** `GROQ_API_KEY` (optional), `GROQ_BASE_URL`, `OLLAMA_BASE_URL`,
  `LLM_TIMEOUT_SECONDS`.

Out:
- LangGraph and `agent_runs` tables (014).
- Agents and their prompts (015).
- Token budgets per day.

## Architecture decisions

- **One adapter, two registrations:** both providers speak the OpenAI chat-completions protocol,
  so one `OpenAICompatibleProvider` class is configured twice: a name, a base URL, an optional
  key, and whether strict JSON schema is requested. `PROVIDER_FACTORIES` maps a name to a
  builder from `Settings`. Adding a provider adds an entry, not an `if`. Providers are built
  once per app (`app.state.llm_providers`) and injected with `Depends`, so tests swap in fakes.
- **No SDKs:** httpx is already a dependency, so no `groq` or `ollama` package.
- **Error translation at the adapter**, as `ProviderError(kind)`:

  | Kind | Raised for |
  |---|---|
  | `unavailable` | timeout, connection error, 5xx |
  | `quota` | 429 |
  | `auth` | 401/403 |
  | `rejected` | other 4xx |
  | `malformed` | the body has no message content |
  | `not_configured` | Groq without a key |

- **Retries and fallback** (coding-standards and architecture.md):
  - Transient (`unavailable`): retried once after a short delay, then the fallback.
  - Malformed or invalid output (unparseable JSON, or a Pydantic validation failure): retried
    once, then the fallback; never stored.
  - `auth`, `rejected`, `not_configured`: go straight to the fallback.
  - `quota` **stops the call** with `PROVIDER_QUOTA_EXCEEDED` ("Quota errors stop the call and
    are reported"). There is never a paid fallback.
  - Everything failed → `PROVIDER_UNAVAILABLE` (503).
- **Audit:** `llm.call` per attempt, metadata `{provider, model, prompt_id, prompt_version,
  outcome, latency_ms, attempt}`; never prompt or answer text. `generate_structured` commits the
  audit rows, also on failure, so callers call it before making their own changes.
- **Prompts:**
  - Stored in `prompts/{prompt_id}/{version}.md` with a `[system]` and a `[user]` section.
  - The user section uses `string.Template` `$names`.
  - Ids and versions are checked against `^[a-z0-9_]+$` / `^v\d+$`, so no path traversal.
  - Every variable passes `sanitize_text` before substitution.
- **Structured output:**
  - `response_format = json_schema` built from the output model's `model_json_schema()`;
    `strict` for Groq.
  - Output models use `extra="forbid"` and required fields, as Groq's strict mode needs.
  - Validation is always ours: providers are never trusted. Unsupported-claim checks are each
    output model's own validators (015).
- **`app_settings`:**
  - `id`, `llm_primary_provider` (CHECK `groq|ollama`), `llm_fallback_enabled`, `llm_models`
    JSON `{groq, ollama}`, timestamps.
  - Defaults: Groq `openai/gpt-oss-20b`, Ollama `llama3.1:8b`.
- **`GET /settings`:** returns the editable LLM block plus read-only, non-secret config
  (`log_level`, `jwt_expires_minutes`, `cors_allowed_origins`, `llm_timeout_seconds`, whether
  the Groq key is set). Never the key or the database path.
- **`GET /settings/providers`:**
  - Calls each provider's `GET /models` (live; the only network call outside generation).
  - Returns per provider: `role` (`primary`/`fallback`/`disabled`), `model`, `configured`,
    `status` (`ok|unreachable|unauthorized|not_configured|error`), `model_available`,
    `latency_ms`, `checked_at`.
  - Never the key.
- **Dashboard health:** gains `providers: {groq: "configured"|"not_configured", ollama: …}`
  without network calls, so health stays fast and offline.

## Edge cases and security

- A provider answering with a 200 but invalid JSON or the wrong shape is retried once, then
  falls back; it is never returned.
- Groq without a key → `not_configured`, with no request sent. The fallback is used if enabled.
- The fallback is disabled and the primary fails → 503.
- PATCH with an unknown provider or extra fields → 422. An empty model name → 422.
- The key is never logged, returned or audited. The adapter's errors carry no response body,
  which could echo the prompt.

## Risks

| Risk | Mitigation |
|---|---|
| Groq's 100/day quota stops calls even when Ollama is running | Documented; the user can make Ollama primary through PATCH /settings |
| Ollama's OpenAI-compatible json_schema support varies by version | Our validation is the gate; a wrong shape is retried and then falls back |
| Free-tier terms change | The choice and its date are recorded here; providers are one registry entry each |

## Files

Create:
- `app/integrations/__init__.py`, `app/integrations/llm/{__init__,base,errors,openai_compatible,registry,prompts}.py`
- `app/models/app_settings.py`, `app/repositories/settings_repository.py`
- `app/services/{settings_service,llm_service}.py`, `app/schemas/settings.py`,
  `app/api/v1/settings.py`
- `migrations/versions/0014_app_settings.py`, `prompts/README.md`
- Tests: `tests/integrations/test_openai_compatible.py`, `tests/integrations/test_prompts.py`,
  `tests/services/test_llm_service.py`, `tests/api/test_settings.py`

Modify:
- `app/core/config.py`, `app/core/exceptions.py`, `app/core/dependencies.py`, `app/main.py`
- `app/models/__init__.py`, `app/api/router.py`
- `app/services/dashboard_service.py`, `app/schemas/dashboard.py`, `app/api/v1/dashboard.py`
- `.env.example`, docs

## Checklist

- [x] Config, errors, adapter, registry, prompt loader
- [x] Settings model, migration 0014, `alembic check`
- [x] llm_service with retries, fallback, validation, audit
- [x] Settings routes and health providers
- [x] Tests (no network), ruff, pytest
- [x] Live check
- [x] Docs and handover

## Implementation decisions and deviations

- **Fake providers by default:** the `app` test fixture installs fake providers, and
  `make_settings` pins `groq_api_key=None`. A `GROQ_API_KEY` set in the developer's environment
  had leaked into test settings (found by a failing test; the value was never read). Now no test
  can see a real key or reach a local Ollama.
- **Shared fake:** `tests/fakes.py` holds the scripted `FakeProvider`, used by the service tests,
  the API tests and the fixture.
- **Timeout:** the default timeout is 60 s, not 30: a local 8B model can be slow on CPU.
- **Prompt and output models:** no prompt file ships yet. The loader is tested with temporary
  prompts, and the first real prompts arrive with their agents (015). Unsupported-claim
  rejection is shown in a test: an output-model validator that rejects unknown skills makes the
  reply invalid, so it is retried, then falls back, and is never returned.

## Summary

A free-tier-only LLM layer:
- **Interface:** `LLMProvider` (`generate`, `health_check`, `configured`).
- **Adapter:** one OpenAI-compatible httpx adapter, registered twice (Groq, Ollama).
- **Prompts:** versioned prompts in `prompts/`, with sanitized variables.
- **`llm_service.generate_structured`:** Pydantic-validated JSON output, one retry for a
  transient failure or an invalid reply, a fallback to the other free provider, a hard stop on
  quota, and an audit row per attempt (metadata only).
- **Settings:** `GET/PATCH /settings` (provider choices), `GET /settings/providers` (live
  status), and provider configuration in dashboard health.

## Architecture Notes

- No provider SDKs: httpx was already a dependency. A new provider is one registry entry.
- Errors are translated at the adapter into kinds. Retry, fallback and stop are decided only in
  `llm_service`.
- `generate_structured` commits its audit rows, also on failure: call it before changing other
  data in the same session.
- Providers are built once per app (`app.state.llm_providers`) and injected with `LLMProviders`.

## Database Changes

Migration `0014_app_settings`: the `app_settings` table. It round-trips down and up and passes
`alembic check`.

## API Changes

- **New:** `GET /settings`, `PATCH /settings`, `GET /settings/providers`.
- **Changed:** `GET /dashboard/health` gains `providers`.
- **New error codes:** `PROVIDER_UNAVAILABLE` and `PROVIDER_QUOTA_EXCEEDED` (503) are now
  implemented.
- **New `.env` variables:** `GROQ_API_KEY`, `GROQ_BASE_URL`, `OLLAMA_BASE_URL`,
  `LLM_TIMEOUT_SECONDS` (in `.env.example`).

## Frontend Changes

A settings screen can show and change the primary provider, the fallback switch and the model
names, and show live provider status. Dashboard health has a `providers` field.

## Test Results

- `tests/integrations/test_openai_compatible.py` (httpx MockTransport):
  - request shape, strict schema, bearer key;
  - every HTTP and network error kind, with no body leaked;
  - a missing key sends nothing; no auth header for Ollama;
  - health checks.
- `tests/integrations/test_prompts.py`: loading, sanitized rendering, missing variables, path
  traversal blocked, section rules.
- `tests/services/test_llm_service.py`:
  - success, invalid-reply retry, unsupported claims rejected;
  - transient retry then fallback; non-transient straight to fallback;
  - quota stops and the audit is committed;
  - fallback disabled; settings drive the order and models;
  - all failing → 503; metadata-only audit.
- `tests/api/test_settings.py`: auth, defaults, key never returned, partial PATCH and audit,
  validation, provider roles and status, dashboard providers.
- Full suite: **601 passed** in 58 s. ruff check, ruff format, and `alembic check` are clean.
- **Live check** (uvicorn on 127.0.0.1, scratch database, `GROQ_API_KEY` cleared so nothing
  went to Groq, Ollama not running):
  - settings defaults; Groq `not_configured`, Ollama `unreachable`;
  - PATCH made Ollama primary with `qwen2.5:7b`, and the roles swapped;
  - an unknown provider → 422;
  - health listed the provider configuration.
- **Not verified:** no real generation was run against Groq or Ollama.

## Future Work

- **014/015:** the first prompts and output models; `agent_runs` / `agent_audit_logs` records
  for provider calls.
- **Groq quota:** Groq's daily quota stops calls even when Ollama is up (the documented
  "quota stops the call" rule). If that proves too strict, decide whether a quota error may
  fall back to the *free local* provider.
- **Live smoke test:** an opt-in check (not in the default run) that calls a real provider when
  a key is set.
