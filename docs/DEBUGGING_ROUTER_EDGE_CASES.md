# Debugging Router Edge Cases

Reference notes for edge cases and contract behavior in
`backend/app/routers/debugging.py` (`POST /debugging/`), verified against
the current router, `CodeRequest`/`DebuggingResponse` in
`backend/app/schemas.py`, the sanitizers in `backend/app/sanitize.py`,
the rule-based engine in `backend/app/services/code_assistant.py`, and
the rate-limit middleware in `backend/app/main.py`.

## 1. Endpoint and Authentication

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/debugging/` | Detect bugs and code issues in a snippet |

- The router is registered with prefix `/debugging` and a single
  `POST /` route, so the canonical path has a trailing slash.
- There is **no authentication**: the handler takes only the request
  body (no `Depends(...)` auth dependency) and no global auth
  middleware protects it. Unauthenticated callers get the same
  response as signed-in ones.
- Analysis is fully **rule-based** (regex bug patterns, Python AST
  analyzers, tree-sitter syntax checks). No LLM/provider call is made,
  so provider outages, missing API keys, and LLM timeouts cannot fail
  this endpoint.
- A successful analysis always returns `200`, including when issues
  are found and when the submitted code has syntax errors (see §5).

## 2. Request Constraints

| Field | Type | Required | Constraints |
| --- | --- | --- | --- |
| `code` | string | Yes | Non-blank after stripping; at most 50,000 characters |
| `language` | string or null | No | Optional hint; defaults to `null` (auto-detect) |

### Validation edge cases (`422`)

All of these return `422` before any analysis runs:

- `code` missing, `null`, or not a string.
- `code` empty or whitespace-only. The schema validator raises
  `code must not be empty`; the detail is FastAPI's structured
  validation list, not a plain string.
- `code` longer than 50,000 characters
  (`code exceeds 50,000 character limit`). Exactly 50,000 characters
  is accepted; the limit is checked on the raw value, before
  sanitization.
- `language` present but not a string (for example a number).
- Code that becomes empty **after sanitization** — for example a
  payload containing only null bytes (`"\u0000"`) or only ANSI escape
  sequences (`"\u001b[31m\u001b[0m"`). This passes schema validation
  (it is not blank) but the router strips it to nothing and returns
  `422` with the plain-string detail `"code must not be empty"`.
- `code` or `language` that cannot be encoded as UTF-8 (for example a
  lone surrogate such as `"\ud800"`). The router encodes each field
  before sanitization and returns `422` with the plain-string detail
  `"<field> must contain valid Unicode"`.
- Unknown extra fields in the JSON body are ignored, not rejected.

### Sanitization

- `code` is passed through `sanitize_code_input()` and then
  `.strip()`-ed. Null bytes and ANSI escape sequences are removed;
  HTML is deliberately **not** escaped, so `<`, `>`, and `&` survive
  verbatim.
- The response `code` field echoes this **sanitized, stripped** code,
  not the raw request payload. Leading/trailing whitespace, null
  bytes, and ANSI sequences in the input do not come back.
- `language` is passed through `sanitize_language_hint()`: it is
  trimmed, control characters and ANSI sequences are stripped, an
  empty result becomes `null`, and the hint is truncated to 32
  characters. A hint such as `"  python\u0007\u001b[31m  "` therefore
  still resolves to Python.

## 3. Language Detection and the `language` Hint

- A **recognized** hint always wins over auto-detection. Recognized
  values (case-insensitive) are `python`/`py`, `javascript`/`js`,
  `typescript`/`ts`, `java`, `cpp`/`c++`/`cxx`, `swift`, `php`,
  `rust`/`rs`, `kotlin`/`kt`/`kts` — more than the five values the
  schema description lists. Note that no bug pattern targets Swift
  or Kotlin, so those hints can only ever produce a
  `Language Mismatch` issue or a clean result.
- An **unrecognized** hint (for example `"cobol"`) is not an error.
  It is silently ignored and the language is auto-detected from code
  signatures instead; no `422` is returned.
- With no hint and no recognizable signature, the detected language
  is `"Unknown"`. No bug pattern lists `"Unknown"` (or `"All"`) among
  its languages, so nothing can match and the result is always a
  clean `200`, whatever the code contains.
- If a recognized hint disagrees with the code — the inferred
  language scores strictly higher than the selected one — the first
  issue in the list is a `Language Mismatch` **error** at line 1
  (`The selected language is X, but the code appears to be Y.`), and
  the remaining checks still run against the **selected** language,
  not the inferred one. Equal scores do not trigger the mismatch.

## 4. Response Shape

```json
{
  "issues": [
    {
      "type": "Eval Usage",
      "line": 1,
      "description": "...",
      "suggestion": "...",
      "severity": "error",
      "code_snippet": "x = eval(user_input)",
      "code_context": "..."
    }
  ],
  "summary": "Found 1 issue(s): 1 error(s), 0 warning(s), 0 info.",
  "clean": false,
  "error_count": 1,
  "warning_count": 0,
  "info_count": 0,
  "code": "x = eval(user_input)"
}
```

- `issues` is a list of plain dicts (`list[dict]` in the schema), so
  issue objects are not re-validated against the `Issue` model on the
  way out. Keys are `type`, `line`, `description`, `suggestion`,
  `severity`, `code_snippet`, and `code_context`; `code_context`
  carries two lines of surrounding context.
- Issues are **de-duplicated by `type:line`** — the same pattern
  firing twice on one line (for example from both the regex rules
  and an AST analyzer) appears once. The same pattern on different
  lines appears once per line.
- Line numbers are 1-based and refer to the sanitized, stripped code,
  so stripping leading blank lines shifts reported lines up.
- Clean result: `issues` is `[]`, `clean` is `true`, all three
  counts are `0`, and `summary` is exactly
  `"✅ No issues detected!"`.
- With issues: `clean` is `false` and `summary` is
  `Found <total> issue(s): <errors> error(s), <warnings> warning(s), <infos> info.`
- Severity counts use exact matches on `"error"`, `"warning"`, and
  `"info"`. An issue with a missing or different severity still
  counts toward the total and makes `clean` false, but increments
  none of the three counters, so the counts can sum to less than the
  total in the summary.

## 5. Analysis Behaviour Edge Cases

- **Python syntax errors do not fail the request.** The AST
  analyzers swallow `SyntaxError`/`ValueError`/`RecursionError`/
  `MemoryError` (and log-and-swallow any other analyzer exception),
  returning no AST findings; the regex rules still run and the
  response is a normal `200`.
- For JavaScript, TypeScript, Java, and C++, a tree-sitter parse
  error adds one `Syntax Error` issue (severity `error`) at the
  first error location, and the regex rules still run afterwards.
  Other languages get no syntax check.
- Submitted code is never executed — detection is static pattern
  matching only, so hostile or non-terminating code is safe to send.
- There is no per-request analysis timeout in the router itself;
  the `504` path below only triggers if the engine raises
  `TimeoutError`.

## 6. Error Handling

Language detection and bug detection are **not** allowed to escape as
unhandled errors. The handler wraps `detect_language()` and
`run_bug_detection()` in a single `try/except`, logs every failure, and
returns a bounded `HTTPException`. Internal exception text is logged
server-side but never returned to the client, except for `ValueError`
whose message becomes the `detail`.

| Status | When | `detail` |
| --- | --- | --- |
| `200` | Analysis completed (clean or with issues) | — |
| `422` | Schema validation failed (missing/blank/oversized/non-string `code`, non-string `language`) | Structured validation list |
| `422` | `code`/`language` not encodable as UTF-8 (see §2) | `"code must contain valid Unicode"` / `"language must contain valid Unicode"` |
| `422` | Code empty after sanitization | `"code must not be empty"` |
| `422` | Engine raised `ValueError` | The exception's message, or `"Invalid input for debugging analysis."` if blank |
| `429` | Rate limit exceeded (see §7) | `"Rate limit exceeded. Max 30 requests/minute."` |
| `500` | Engine raised any other exception | `"Failed to run code debugging."` |
| `500` | Engine returned a non-list, or a list containing non-dict items | `"Failed to run code debugging."` |
| `504` | Engine raised `TimeoutError` | `"Debugging analysis timed out."` |

- An `HTTPException` raised inside the engine is re-raised
  unchanged, preserving its status code and detail.
- The `504` and engine-`422` statuses are real runtime behaviour but
  are **not** listed in the route's documented `responses`, which
  only declare `200`, `422`, `429`, and `500`.
- Report building (`build_debugging_report`) runs outside the
  `try/except`; it only tallies severities, so in practice it does
  not raise on the validated issue list.

### Logging behaviour

Every handled path logs a structured event on the
`app.routers.debugging` logger. The log lines carry the sanitized
language hint, the exception type, timings, and result sizes; the
submitted code itself is never logged (only its length).

| Event | Level | When | Fields |
| --- | --- | --- | --- |
| `debugging_request_rejected` | `WARNING` | Code empty after sanitization (`422`) | `reason=empty_code` |
| `debugging_timed_out` | `ERROR` | Engine raised `TimeoutError` (`504`) | `language_hint`, `error_type`, `duration_ms` |
| `debugging_invalid_input` | `WARNING` | Engine raised `ValueError` (`422`) | `language_hint`, `error_type`, `duration_ms` |
| `debugging_failed` | `ERROR` (with traceback) | Engine raised any other exception (`500`) | `code_length`, `language_hint`, `error_type`, `duration_ms` |
| `debugging_invalid_response_shape` | `ERROR` | Engine result was not a list of dicts (`500`) | `result_type` |
| `debugging_completed` | `INFO` | Issue list accepted | `language`, `issues`, `errors`, `warnings`, `infos`, `duration_ms` |

- `language_hint` is the sanitized hint, or the literal `none` when the
  request had no hint (or the hint sanitized away).
- `duration_ms` is measured from before the engine call, so the
  timeout/`ValueError`/`500` logs report how long the failing call ran.
- The `500` path uses `logger.exception(...)`, so the traceback and
  exception text live in the server logs while the response body only
  carries `"Failed to run code debugging."` — internal details such as
  DSNs or secrets cannot leak to the caller.

## 7. Rate Limiting

- `POST /debugging/` is rate limited per client IP by middleware in
  `main.py`, default **30 requests per rolling 60-second window**,
  configurable via the `RATE_LIMIT_PER_MINUTE` environment variable
  (read once at startup).
- The budget is **shared** across `/explanation/`, `/debugging/`,
  `/suggestions/`, `/analyze/`, and `/analyze/dependencies/audit` —
  calls to the other analysis endpoints consume the same allowance.
- The middleware counts the request **before** validation, so
  requests that fail with `422` still consume quota. Only the exact
  path `/debugging/` is matched.
- Over the limit, the response is `429` with detail
  `"Rate limit exceeded. Max <limit> requests/minute."` and a
  `Retry-After: 60` header (the full window, not the exact time
  until the oldest request expires).
- Responses carry `X-RateLimit-Limit` and `X-RateLimit-Remaining`
  headers, plus `X-Process-Time-Ms`.
- The limiter is in-memory and per-process: counters reset on
  restart and are not shared between workers/replicas. The client
  IP is the direct connection peer (`request.client.host`), so
  clients behind one proxy/NAT share a single budget.
