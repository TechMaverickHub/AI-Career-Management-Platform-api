# Prompts

Every prompt the app sends to an LLM lives here, versioned. Python code never holds prompt text
(CLAUDE.md, coding-standards.md).

## Layout

`prompts/{prompt_id}/{version}.md`. For example, `prompts/match_explanation/v1.md`.

- `prompt_id`: lower case, digits and `_`.
- `version`: `v1`, `v2`, ... A changed prompt is a **new version file**. An existing version is
  never edited, so audit records (which store `prompt_id` and `version`) keep meaning the same
  text.

## Format

```
[system]
Fixed instructions. Ask for JSON that follows the given schema; say what may not be claimed.

[user]
Data for this call, as $placeholders: $profile_summary, $job_description
```

- **Markers:** each marker sits on its own line. Both sections are required, and each appears
  once.
- **Placeholders:** the `[user]` section is a Python `string.Template`. Use `$name` or
  `${name}`, and `$$` for a literal `$`.
- **Values:** every value passes `app/utils/sanitization.sanitize_text` before it is inserted.
  Callers pass only data that may leave the machine: no contact details, recruiter records,
  resumes, salaries or conversations.

## Use

```python
prompt = load_prompt("match_explanation", "v1")
result = llm_service.generate_structured(session, providers, prompt, variables, OutputModel)
```

The output model (Pydantic, `extra="forbid"`, every field required) is the JSON schema sent to
the provider and the validator of the reply. A reply that fails validation is retried once and
never stored.
