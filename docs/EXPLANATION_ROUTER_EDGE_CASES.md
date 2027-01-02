# Explanation Router Edge Cases

Reference notes for edge cases and contract behavior in
`backend/app/routers/explanation.py` (`POST /explanation/`), registered in
`backend/app/main.py` with prefix `/explanation`.

The explanation is produced by the rule-based engine in
`backend/app/services/code_assistant.py` (`detect_language()` +
`run_explanation()`). This endpoint does **not** call an LLM provider, so
there is no provider/API-key failure mode on this route; the `504`/`500`
paths below exist for engine errors, not network calls.

## Authentication

- **No authentication required.** The route declares no auth dependency and
  `main.py` adds no global auth middleware, so anonymous callers can use it.
  Sending an `Authorization` header is harmless but ignored.

## Request & Validation Edge Cases

Payloads are validated against `CodeRequest` (`backend/app/schemas.py`)
before the handler runs:

- **Missing or non-string `code` (`422`)** — `code` is required and must be
  a string; FastAPI/Pydantic returns its standard validation error body
  (`detail` is a list of field errors, not a plain string).
- **Empty or whitespace-only `code` (`422`)** — the schema validator rejects
  code whose `.strip()` is empty with `code must not be empty`.
- **Oversized `code` (`422`)** — code longer than 50,000 characters
  (`MAX_CODE_CHARS`) is rejected with
  `code exceeds 50,000 character limit`. Exactly 50,000 characters is
  accepted. The limit counts characters, not bytes.
- **Code that is only null bytes / ANSI escapes (`422`)** — the handler
  runs `sanitize_code_input()` (strips `\x00` and ANSI CSI sequences) and
  then `.strip()`; if nothing remains it raises `422` with detail
  `code must not be empty` (here `detail` is a plain string, unlike the
  schema-validation body above). Null bytes and ANSI sequences embedded in
  otherwise real code are removed before analysis, not rejected.
- **Leading/trailing whitespace is trimmed** before analysis, so
  `line_count` and the summary never count blank padding at the edges.
  Interior blank lines are kept (see Response Shape).
- **Extra fields are ignored** — unknown JSON fields do not cause an error
  (Pydantic default), and `language` may be omitted or `null`.

### The `language` hint

- The hint is normalized by `sanitize_language_hint()`: surrounding
  whitespace and control characters are stripped, an empty/whitespace-only
  hint becomes `null`, and the hint is truncated to 32 characters.
- A **recognized** hint always wins over auto-detection, even if the code
  clearly looks like another language. Recognized aliases
  (case-insensitive): `python`/`py`, `javascript`/`js`,
  `typescript`/`ts`, `java`, `cpp`/`c++`/`cxx`, `swift`, `php`,
  `rust`/`rs`, `kotlin`/`kt`/`kts`. The response `language` is the
  canonical display name (e.g. `js` → `JavaScript`, `cpp` → `C++`).
- An **unrecognized** hint (e.g. `"cobol"`, `"golang"`) is silently
  ignored — it is not a `422`. The engine falls back to signature-based
  auto-detection, and if no signature matches, `language` is `"Unknown"`
  and the explanation is still generated.
- Note the schema description lists only `python`, `javascript`,
  `typescript`, `java`, `cpp`, but the engine also accepts the
  Swift/PHP/Rust/Kotlin aliases above.

## Rate Limiting (`429`)

- `POST /explanation/` is rate-limited in `main.py` middleware to
  **30 requests/minute per IP** by default (configurable via the
  `RATE_LIMIT_PER_MINUTE` environment variable; the window is a rolling
  60 seconds). The budget is shared with `/debugging/`, `/suggestions/`,
  `/analyze/`, and `/analyze/dependencies/audit` — calls to those routes
  consume the same per-IP allowance.
- The limit is checked before routing/validation, so invalid payloads
  still consume budget, and a rate-limited caller gets `429` even for a
  malformed body.
- A `429` response has detail
  `Rate limit exceeded. Max 30 requests/minute.` (the number reflects the
  configured limit) and headers `Retry-After: 60`,
  `X-RateLimit-Limit`, and `X-RateLimit-Remaining: 0`. Successful and
  error responses from the app also carry `X-RateLimit-Limit` /
  `X-RateLimit-Remaining` and `X-Process-Time-Ms` headers.
- The middleware matches the exact path `/explanation/`. A request to
  `/explanation` (no trailing slash) is answered with FastAPI's `307`
  redirect to `/explanation/` and is not itself counted; the redirected
  request is.

## Response Shape

`200` responses follow `ExplanationResponse` with exactly these fields:
`language`, `summary`, `key_points` (list of strings), `complexity`,
`line_count`, `function_count`, `class_count`, `cyclomatic_complexity`,
and `complexity_risk`. The submitted code is **not** echoed back.

- **`line_count` counts all lines, including interior blank lines**, even
  though the schema describes it as "non-blank lines". Only the
  `key_points` text ("N non-blank lines of code") uses the non-blank
  count. Example: `"a = 1\n\n\nb = 2"` reports `line_count: 4` while the
  key point says 2 non-blank lines.
- **`complexity`** is one of `Beginner`, `Intermediate`, `Advanced`, or
  `Expert` (the schema text omits `Expert`). It is estimated from
  non-blank, non-`#`-comment line count plus branch/function counts, so
  comment-only padding does not raise it.
- **`complexity_risk`** is `Simple` (score ≤ 5), `Moderate` (≤ 10),
  `High` (≤ 20), or `Very High` (> 20) — not the
  Low/Medium/High/Very High wording in the schema description. The score
  is keyword-based (decision keywords + 1), so keywords inside strings or
  comments also count.
- **`function_count` / `class_count` are regex-based**, not AST-based:
  `def name(`, `function name(`, `name = (...) =>`, and `fn name(` count
  as functions; any `class Name` text counts as a class, including inside
  comments or strings. At most 5 function names and 3 class names are
  listed in `key_points`, but the counts include all matches.
- **Syntax errors do not fail the request.** The engine never parses the
  code, so unparseable or nonsense input still returns `200` with a
  generic summary; there is no "invalid code" error for syntactically
  broken snippets.
- **Recursion note is heuristic**: a function whose name appears as a call
  anywhere after removing the first `def name` text adds a
  "Recursive call detected" key point, even if the call is in a comment
  or another scope.

## Error Handling

The handler wraps `detect_language()` and `run_explanation()` and maps
failures as follows; internal exception text is logged, never returned:

- **`504`** — a `TimeoutError` from the engine returns
  `{"detail": "Explanation analysis timed out."}`.
- **`422`** — a `ValueError` from the engine returns the exception's
  message as `detail`, or `Invalid input for explanation analysis.` if
  the message is empty. (With schema-validated input this is hard to
  reach through the API; it mainly guards direct engine misuse.)
- **`500`** — any other exception, or an engine result that is not a
  dict, returns `{"detail": "Failed to generate code explanation."}`.
- An `HTTPException` raised inside the engine would pass through
  unchanged with its own status code and detail.
- If the engine returns a dict missing response fields, FastAPI response
  validation fails and the caller sees a generic `500` instead of a
  partial body.

## Documented Status Codes

| Status | Meaning |
| --- | --- |
| `200` | Explanation generated successfully |
| `307` | `/explanation` redirected to `/explanation/` |
| `422` | Validation error (`code` missing, empty, or over 50,000 characters; or empty after sanitization) |
| `429` | Rate limit exceeded (default max 30 requests/minute per IP, shared with other analysis routes; check `Retry-After`) |
| `500` | Explanation generation failed |
| `504` | Explanation analysis timed out |
