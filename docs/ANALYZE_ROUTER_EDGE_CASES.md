# Analyze Router Edge Cases

Reference notes for edge cases and contract behavior in
`backend/app/routers/analyze.py`, mounted in `backend/app/main.py` with
prefix `/analyze`. The router exposes five endpoints:

| Endpoint | Purpose |
| --- | --- |
| `POST /analyze/` | Full analysis (explanation + debugging + suggestions) |
| `POST /analyze/stream` | Same sections streamed as Server-Sent Events |
| `GET /analyze/stream` | SSE variant taking `code`/`language` as query parameters |
| `POST /analyze/zip/` | Full analysis of source files inside an uploaded ZIP |
| `POST /analyze/dependencies/audit` | Exact dependency versions checked against OSV.dev |

## Authentication

- **No authentication on any analyze endpoint.** The router declares no
  `Depends(...)` auth dependency and never reads an `Authorization`
  header, so anonymous callers can use every endpoint above. The only
  gate is the per-IP rate limit described below, and it does not cover
  all five endpoints.

## Rate Limiting

- Rate limiting lives in middleware in `backend/app/main.py`, not in the
  router. It applies only to exact paths `/analyze/` and
  `/analyze/dependencies/audit` (plus `/explanation/`, `/debugging/`,
  `/suggestions/`).
- **`POST /analyze/stream`, `GET /analyze/stream`, and
  `POST /analyze/zip/` are not rate limited** — their paths are not in
  the middleware list, even though ZIP analysis is the most expensive
  endpoint. Their responses still carry `X-RateLimit-Limit` /
  `X-RateLimit-Remaining` headers, but the remaining value is the full
  limit and never decreases for them.
- The limit is **30 requests/minute per IP** by default, configurable
  via `RATE_LIMIT_PER_MINUTE`, in a sliding 60-second window keyed by
  client IP (`"unknown"` when the client address is missing).
- Exceeding it returns `429` with body
  `{"detail": "Rate limit exceeded. Max 30 requests/minute."}` (the
  number reflects the configured limit), `Retry-After: 60`, and
  `X-RateLimit-Remaining: 0`. The rejected request is not counted
  against the window.
- Because the path match is exact, `POST /analyze` (no trailing slash)
  is redirected by FastAPI to `/analyze/` and the rate-limit check runs
  on the original path, so the redirect response itself is not limited;
  the follow-up request to `/analyze/` is.

## `POST /analyze/`

### Request validation

- The body is `CodeRequest` (`backend/app/schemas.py`): `code` is
  required, must be non-blank after stripping, and must be at most
  **50,000 characters**. Missing, empty/whitespace-only, non-string, or
  oversized `code` returns `422` from Pydantic validation before the
  handler runs (`code must not be empty` /
  `code exceeds 50,000 character limit`).
- The handler sanitizes `code` (null bytes and ANSI escape sequences
  are stripped; HTML is deliberately not escaped) and re-checks for
  emptiness. Code consisting only of null bytes/ANSI sequences passes
  schema validation but becomes empty after sanitization and returns
  `422` with `{"detail": "code must not be empty or whitespace"}` — a
  plain string detail, unlike the list-shaped Pydantic `422` body.
- `language` is optional. It is trimmed, stripped of control
  characters, truncated to 32 characters, and an empty/whitespace value
  becomes `null` (auto-detect). Unknown language values are not
  rejected with an error; they are passed to language detection as a
  hint.

### Caching

- Results are cached under namespace `analyze:v2:hybrid` or
  `analyze:v2:rule-based` depending on whether the LLM client is
  enabled, keyed by the sanitized language hint (`auto` when absent)
  plus the sanitized code. Two requests whose code differs only in
  null bytes/ANSI sequences therefore share a cache entry.
- Cache hits return the stored payload unchanged with header
  `X-Cache: HIT`; misses return `X-Cache: MISS`. A degraded
  (LLM-failed) result is cached exactly like a successful one, so a
  transient provider failure can be replayed from cache until expiry.
- The cache is only consulted after validation and sanitization, so
  invalid requests are never served from or written to the cache.

### LLM / provider failure behavior

- Analysis runs through `hybrid_analysis()`. With the LLM disabled the
  response is rule-based (`provider: "rule-based"`,
  `model: "qyverix-engine-v3"`, `mode: "rule-based"`).
- **LLM failure never fails the request.** Any provider error,
  timeout, or malformed LLM payload degrades to the rule-based result
  with `mode: "degraded"` and HTTP `200`; debugging issues always come
  from the rule engine even in `mode: "hybrid"`.
- Vulnerability correlation runs only when the suggestions payload
  contains dependencies; otherwise `vulnerabilities` is `[]` and no
  external lookup happens.
- Exceptions outside the LLM path (for example in the rule engine or
  vulnerability correlation) are not caught by the router and surface
  as unhandled `500` responses; nothing is cached in that case.

## `POST /analyze/stream` and `GET /analyze/stream`

- Both return `text/event-stream` with headers
  `Cache-Control: no-cache` and `X-Accel-Buffering: no`, and emit four
  SSE `data:` events in order: `explanation`, `debugging`,
  `suggestions`, then `done` carrying `provider: "rule-based"`,
  `model: "qyverix-engine-v3"`, and `analysis_time_ms`.
- **Streaming is always rule-based.** It never calls the LLM, even when
  hybrid analysis is enabled for `POST /analyze/`, and it does not use
  the analyze cache.
- The `debugging` event's `summary` is
  `Found <total> issue(s): <errors> error(s), <warnings> warning(s), <infos> info.`,
  or `✅ No issues detected!` with `clean: true` when there are no
  issues. Severity counts use exact matches on `error`/`warning`/`info`.
- `POST` validates the body with `CodeRequest` (same `422` behavior as
  above) and returns `422` `code must not be empty or whitespace` for
  code that sanitizes to empty.
- `GET` takes `code` (required) and `language` (optional) as query
  parameters, so the code travels in the URL and is subject to URL
  length limits in proxies/browsers. A missing `code` parameter is a
  standard FastAPI `422`. Empty/whitespace (or sanitizes-to-empty)
  `code` returns **`400`** `code must not be empty or whitespace` —
  note the different status code from the `POST` variant. Code over
  50,000 characters is then validated through `CodeRequest` and
  returns `422` with the plain-string detail
  `code exceeds 50,000 character limit`.
- Errors raised after streaming has started cannot change the already
  sent `200` status; the stream simply ends without a `done` event.

## `POST /analyze/zip/`

### Upload-level validation

- The uploaded filename must end in `.zip` (case-insensitive);
  anything else, including a missing filename, returns `400`
  `Only .zip uploads are supported`. The file content is not sniffed
  before this check.
- Uploads are capped at **10 MB compressed**, enforced twice: a
  `Content-Length` pre-check and a chunked read that aborts past the
  limit. Both return `413`, with slightly different messages
  (`ZIP file too large (max 10MB)` vs
  `ZIP file exceeds size limit during upload (max 10MB)`). A malformed
  non-numeric `Content-Length` header raises an unhandled `500`.
- An empty upload returns `400` `Uploaded ZIP file is empty`; a
  non-ZIP payload with a `.zip` name returns `400` `Invalid ZIP file`;
  an archive with no file members (only directories) returns `400`
  `ZIP file does not contain any files`.

### Member handling

- Members under ignored directories (`.git`, `node_modules`,
  `__pycache__`, `dist`, `build`, `target`, `.venv`, and similar,
  matched case-insensitively on any path segment) are skipped
  silently — they do not appear in `skipped_files`.
- Unsafe paths (absolute paths, `..` segments, drive-letter prefixes)
  are skipped and reported as `<name> (unsafe path)`; backslashes are
  normalized to `/` first, and reported names have leading slashes
  stripped.
- Supported source extensions: `.py`, `.js`, `.ts`, `.java`, `.cpp`,
  `.cc`, `.cxx`, `.c`, `.h`, `.hpp`, `.php`, `.rs`, `.kt`, `.kts`, and
  `.txt` (language auto-detected). Anything else is skipped as
  `(unsupported file type)`. Extension matching is case-insensitive,
  but only the final suffix counts (`archive.py.zip` is unsupported,
  `main.PY` is Python).
- At most **20 source files** are analyzed; further supported files
  are skipped as `(file limit reached)`. Dependency manifests do not
  count toward this limit.
- A single source file over **2 MB** decompressed aborts the whole
  request with `400` `File '<name>' exceeds 2MB limit after
  decompression` — it is not skipped. Likewise, analyzed source
  totaling over **5 MB** aborts with `400`
  `ZIP source files exceed the 5MB total limit`. Both checks use the
  archive-declared size before decompression and the actual read size
  after, so a lying header cannot bypass them. Note the asymmetry:
  an oversized dependency manifest is only skipped, while an
  oversized source file fails the entire upload.
- Password-protected members are skipped (`(password protected)`, or
  `(password protected dependency manifest)` for manifests) based on
  the encryption flag bit, without attempting decryption.
- Members that cannot be decompressed (bad CRC, unsupported
  compression, truncation) are skipped as `(could not be read)`;
  non-UTF-8 members as `(not UTF-8 text)`; empty/whitespace-only
  members as `(empty file)`. None of these fail the request.
- `skipped_files` is capped at **20 entries**; additional skips still
  happen but are not listed, so `len(skipped_files)` can understate
  the real number skipped, including in the `summary` text.
- If no readable source file remains after skipping, the request
  fails with `400` `ZIP file does not contain readable source files`
  — even if dependency manifests were parsed successfully.

### Dependency manifests, scoring, and response

- Up to **20 dependency manifests** are parsed (further ones are
  skipped as `(dependency manifest limit reached)`); each must be
  ≤ 2 MB and valid UTF-8, otherwise it is skipped as
  `(dependency manifest exceeds 2MB limit)` or
  `(invalid dependency manifest)`. Parsed dependencies are
  de-duplicated by `(ecosystem, name, version)`, sorted, and returned
  in `dependencies` plus a CycloneDX SBOM in `cyclonedx_sbom`.
- ZIP analysis is always rule-based (`provider: "rule-based"`); the
  LLM is never consulted, and results are not cached.
- `overall_project_score` is the rounded mean of per-file
  `overall_score` values; `grade` maps it to `A` (≥90), `B` (≥75),
  `C` (≥60), `D` (≥40), otherwise `F`. `total_size_bytes` counts only
  analyzed source files, not manifests or skipped members.
- Duplicate filenames inside the archive are not de-duplicated; each
  readable copy is analyzed and listed separately.

## `POST /analyze/dependencies/audit`

- The body must contain `dependencies`: a list of **1 to 500** items,
  each with `name` and `version` (1–256 characters, no surrounding
  whitespace or control characters) and `ecosystem` exactly `npm` or
  `PyPI` (case-sensitive). Any violation, an empty list, or more than
  500 items returns `422`.
- Duplicate coordinates are not de-duplicated before lookup;
  `audited_count` counts results returned, and `findings_count` is the
  total number of advisories across all results.
- If OSV.dev cannot be reached, the endpoint returns `503`
  `OSV.dev vulnerability data is temporarily unavailable; no audit
  result was produced.` — there is no partial-result mode.
- This endpoint is rate limited (see above) and, like the rest of the
  router, requires no authentication, so anonymous callers can trigger
  outbound OSV lookups within the rate limit.

## Documented Status Codes

| Status | Meaning |
| --- | --- |
| `200` | Analysis, stream, ZIP analysis, or audit completed (including degraded LLM results) |
| `400` | ZIP upload/member errors; empty `code` on `GET /analyze/stream` |
| `413` | ZIP upload over 10 MB |
| `422` | Validation error (`code` missing/empty/over 50,000 chars; invalid audit payload) |
| `429` | Rate limit exceeded on `/analyze/` or `/analyze/dependencies/audit` only |
| `500` | Unhandled internal error (rule engine, malformed `Content-Length`, etc.) |
| `503` | OSV.dev unavailable during dependency audit |
