# Suggestions Router Edge Cases

Reference notes for edge cases and contract behavior in `backend/app/routers/suggestions.py` (`POST /suggestions/`), verified against the current `CodeRequest`/`SuggestionsResponse` schemas, `backend/app/sanitize.py`, `detect_language()`/`run_suggestions()` in `backend/app/services/code_assistant.py`, and the router registration and rate-limit middleware in `backend/app/main.py`.

## Endpoint & Authentication

- **Single route** — The router exposes only `POST /suggestions/` (registered with prefix `/suggestions` in `main.py`). There is no `GET` variant; other methods on the path return FastAPI's default `405`.
- **No authentication** — The handler takes only the request body. There is no `Depends(...)` auth dependency on the route, the router, or the app, so anonymous callers can use it. The only gate is the per-IP rate limit below.
- **Success is `200`** — A completed analysis returns HTTP `200` with a `SuggestionsResponse` body (no `201`, nothing is created or stored by this endpoint).

## Request & Validation Edge Cases

- **Body shape** — The body must match `CodeRequest`: `code` (required string) and `language` (optional string, default `null`). A missing `code`, a non-string `code`/`language`, or malformed JSON returns FastAPI/Pydantic's standard `422` validation body before the handler runs.
- **Empty or whitespace-only `code` (`422`)** — The schema validator rejects code where `code.strip()` is empty with the message `code must not be empty`. The handler repeats the check after sanitization (see below) and raises `422` with detail `code must not be empty`, so code made only of null bytes/ANSI sequences — non-empty on the wire, empty after `sanitize_code_input()` and `.strip()` — is also rejected with that detail rather than analysed.
- **Oversized `code` (`422`)** — `code` longer than 50,000 characters (`MAX_CODE_CHARS`) is rejected by the schema validator with `code exceeds 50,000 character limit`. The limit is measured on the raw submitted string, before sanitization or stripping, and exactly 50,000 characters is accepted.
- **Sanitization before analysis** — The analysed code is `sanitize_code_input(req.code).strip()`: null bytes and ANSI escape sequences are removed and leading/trailing whitespace is trimmed. HTML is deliberately **not** escaped, so `<`, `>`, and `&` survive unchanged. Line numbers in suggestions therefore refer to the trimmed code, not necessarily the raw submission.
- **`language` hint normalization** — The hint passes through `sanitize_language_hint()`: it is stripped, null bytes/ANSI/other control characters are removed, an empty result becomes `null` (auto-detect), and anything longer than 32 characters is truncated to 32 before use. A hint of only spaces/control characters behaves exactly like omitting `language`.
- **Recognized hint wins over detection** — If the normalized hint resolves through the alias table (`python`/`py`, `javascript`/`js`, `typescript`/`ts`, `java`, `cpp`/`c++`/`cxx`, `swift`, `php`, `rust`/`rs`, `kotlin`/`kt`/`kts`, case-insensitive), that language is used even if the code looks like a different language. Note this is wider than the schema description, which lists only `python`, `javascript`, `typescript`, `java`, `cpp`.
- **Unrecognized hint is ignored, not an error** — A hint that is not a known alias (e.g. `"cobol"`) does not produce `422`; detection silently falls back to signature-based auto-detection. If no language signature matches either, the language is `"Unknown"` and analysis still runs — only the language-agnostic checks (documentation, function length, magic numbers, testing) can fire.
- **Extra fields are ignored** — `CodeRequest` does not forbid unknown fields, so additional JSON keys are accepted and ignored.

## Rate Limiting

- **30 requests/minute per IP by default (`429`)** — Middleware in `main.py` rate-limits `/suggestions/` together with `/explanation/`, `/debugging/`, `/analyze/`, and `/analyze/dependencies/audit`. The budget is shared across those paths for the same client IP, uses a rolling 60-second window, and is configurable via the `RATE_LIMIT_PER_MINUTE` environment variable (read once at startup; a non-numeric value crashes startup because it is parsed with a bare `int(...)`).
- **`429` shape** — The body is `{"detail": "Rate limit exceeded. Max 30 requests/minute."}` (with the configured limit substituted) and headers include `Retry-After: 60`, `X-RateLimit-Limit`, and `X-RateLimit-Remaining: 0`. The rejected request is not counted against the window.
- **Headers on normal responses** — Responses carry `X-RateLimit-Limit` and `X-RateLimit-Remaining`, plus `X-Process-Time-Ms` and `X-QyverixAI-Version: 3.0.0`. The limiter is in-memory per process, so limits reset on restart and are not shared across workers/replicas. The client IP is `request.client.host` (`"unknown"` if absent, in which case all such callers share one bucket); `X-Forwarded-For` is not consulted.

## Response Shape & Scoring Edge Cases

- **Response fields** — `suggestions` (list), `overall_score` (int), `grade` (str), `next_step` (str), and `dependencies` (list of package names extracted from import/require statements, default `[]`). Each suggestion has `category`, `description`, `priority` (`high`/`medium`/`low`), and optional `line_number`, `line_range`, `code_context`, and `example` (nullable when not applicable).
- **Checks are rule-based and capped per category** — At most one suggestion per check is emitted (documentation, refactoring for the first function over 40 lines, magic numbers, Python error handling, Python type hints, testing, Python logging, JS/TS env validation, C++ `std::endl`), so the list is short and ordered by check, not sorted by priority, despite the schema description saying "highest priority first".
- **Score arithmetic** — `overall_score` starts at 100 and deducts per suggestion: `high` −15, `medium` −7, `low` −3 (an unrecognized priority would deduct 5), clamped to 0–100. With no suggestions the score is 100.
- **Grade thresholds** — The engine maps score to grade as A ≥ 90, B ≥ 75, C ≥ 60, D ≥ 40, otherwise F. This differs from the `SuggestionsResponse.grade` description, which documents D as 45–59 and F below 45; a score of 40–44 returns `D`, not `F`.
- **`next_step` is priority-driven** — When at least one suggestion exists, `next_step` is chosen from the highest priority present (`Address the high-priority items first.` / `...medium-priority items next.` / `...low-priority items when convenient.`), overriding the grade-based message. The grade-based message (e.g. `Excellent code! Consider adding integration tests.` for an A) only survives when there are no suggestions.
- **Language-specific checks need the exact detected language** — Error-handling, type-hint, and logging checks fire only when the language resolves to exactly `Python`; env-validation only for `JavaScript`/`TypeScript`; the `std::endl` check only for `C++`. A wrong-but-recognized hint therefore changes which checks run, and `"Unknown"` disables all of them.
- **Heuristics can false-positive** — Detection is regex/signature based: e.g. the testing check looks for `test_\w+`, `def test`, `unittest`, `pytest`, or `#[test]` anywhere in the text (including comments/strings), and magic numbers are any multi-digit integers not adjacent to identifier characters. Syntactically invalid code is not rejected; it is analysed as text and still returns `200`.

## Error Handling

- **Service `ValueError` → `422`** — A `ValueError` from `detect_language()`/`run_suggestions()` is returned as `422` with the exception's message as `detail` (falling back to `Invalid input for suggestions analysis.` if the message is empty). In practice the schema and handler checks catch empty code first, so this is a defensive path.
- **Timeout → `504`** — A `TimeoutError` from the service layer returns `504` with detail `Suggestions analysis timed out.` The router itself sets no timeout; this only triggers if the service raises one.
- **Unexpected failure → `500`** — Any other exception returns `500` with detail `Failed to generate improvement suggestions.`; the original error is logged, not exposed. An `HTTPException` raised inside the service is re-raised unchanged.
- **Malformed service result → `500`** — If `run_suggestions()` returns a non-dict, the router returns the same `500` detail instead of a broken body. A dict missing required response fields fails `SuggestionsResponse` validation and also surfaces as `500`.
- **Logging never includes code** — Rejection/failure logs record only the reason, the sanitized language hint (or `none`), and the exception type; submitted code is not written to logs by this router.

## Documented Status Codes

| Status | Meaning |
| --- | --- |
| `200` | Analysis completed; `SuggestionsResponse` body |
| `405` | Wrong HTTP method on `/suggestions/` |
| `422` | Validation error (missing/non-string/empty `code`, `code` over 50,000 chars, or service-level invalid input) |
| `429` | Rate limit exceeded (default max 30 requests/minute per IP across analysis endpoints; check `Retry-After`) |
| `500` | Unexpected failure or malformed analysis result (`Failed to generate improvement suggestions.`) |
| `504` | Analysis timed out (`Suggestions analysis timed out.`) |
