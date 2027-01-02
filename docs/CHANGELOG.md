# Changelog

All notable changes to QyverixAI are documented in this file.

## [Unreleased]

### Added
- Added structured observability logs (completion, rejection, timeout, failure) to
  `POST /explanation/` with language, code length, duration, and exception type; 
  submitted source code and secrets are never logged (#1186).
- Added a responsive Community Hub with server-proxied, cached GitHub
  contributor profiles displayed alphabetically in a continuous horizontal rail.
- Added structured GitHub issue forms and least-privilege contributor
  greetings for first-time issues/PRs and merged PRs, with duplicate-comment
  markers and no execution of pull-request code.
- Added a persistent System theme preference that follows operating-system
  color-scheme changes alongside explicit Light and Dark modes.
- Added a visible API connection panel with a configurable endpoint, quiet
  startup status check, and manual readiness diagnostics including API and
  database response times.
- Added dependency inventory and CycloneDX 1.5 SBOM export to ZIP project
  analysis. The inventory reads resolved packages from `package-lock.json`
  and exact `==` pins from `requirements.txt`; it does not resolve ranges.
- Added an explicit, bounded OSV.dev audit for exact npm and PyPI dependency
  versions. It sends only package coordinates after the user clicks, displays
  returned advisories safely, and reports service errors instead of a clean result.
- Added a responsive, accessible analysis status banner (`#analysisStatusBanner`,
  plus active button label and `aria-busy` state) in `frontend/index.html`
  backed by `QyverixSecurity.buildAnalysisStatusState` in
  `frontend/security-utils.js`, surfacing idle, running, completed, and failed
  analysis states clearly across desktop and mobile (#1340).
- Added a bucketed Prometheus request latency histogram
  (`qyverixai_analyze_request_duration_seconds`, labelled by `endpoint`,
  `cache_status`, and `outcome`) across core analysis endpoints (`/analyze/`,
  `/analyze/stream`, `/analyze/zip/`, `/explanation/`, `/debugging/`, and
  `/suggestions/`) (#1404).
- Added a responsive, accessible Shared Analysis Summary panel
  (`#shareSummaryPanel`) in `frontend/index.html` backed by share parsing and
  expiry helpers in `frontend/security-utils.js`, letting users inspect shared
  link metadata, 7-day expiry status, and a summary overview via token/URL or
  `?share=` query parameter before loading the full report (#1409).
- Added a quick plain-text summary copy/export action (`#export-txt-btn`) in
  `frontend/index.html` backed by `QyverixSecurity.buildPlainTextSummary` in
  `frontend/security-utils.js`, formatting key findings and quality scores
  consistently across single-file and ZIP project analyses (#1402).
- Added hybrid rule+LLM analysis to `POST /analyze/`: LLM enrichment
  (explanation insight, suggestions, `optimized_version`) layered on top of
  deterministic rule-based debugging, with graceful `degraded` fallback on LLM
  failure and mode-aware caching.
- Added regression tests for the LLM analysis service (`llm_analysis.py`).
- Added a dedicated changelog page in `docs/CHANGELOG.md`.
- Added changelog guidance for contributors and PR authors.
- Added `POST /auth/logout` to revoke the caller's access token.
- Added an append-only audit log for privileged admin actions, with a
  queryable `GET /admin/audit-logs` endpoint and admin-gated user role
  management (`PUT /admin/users/{id}/role`) and deletion
  (`DELETE /admin/users/{id}`).


### Changed
- Changed the visual palette to an accessible ink-and-teal identity, refined
  display typography and focus/theme tokens, and added consistent responsive
  Community Hub components with reduced-motion support.
- Changed stale-work automation to label inactive issues and PRs for review
  without automatically closing either based on age.
- Linked the changelog from `README.md` for faster discoverability.
- Hardened LLM structured JSON parsing in `llm_analysis.py` with safer
  markdown-fence stripping, schema checks, and retries with backoff on
  parse failures.

### Fixed
- Fixed debugging router validation to reject malformed Unicode inputs with HTTP 422 (#1176).
- Bounded upload file reads to enforce the configured size limit without reading the entire file (#1194).
- LLM analysis now respects the configured `MAX_CODE_CHARS` limit and
  rejects malformed message roles with a consistent, non-retryable
  input validation error instead of raising `TypeError` (#1224).
- `Promise Not Awaited` no longer reports a `fetch()` or `new Promise()` that is
  awaited, returned or followed by `.catch()`, including chains split over
  several lines and calls inside `await Promise.all([...])`.
- `POST /history/` now returns 422 instead of 500 for text that is not valid
  Unicode, and `GET /history/search` treats `%`, `_` and `\` as plain text
  instead of `LIKE` wildcards (#1308).
- Consolidated responsive CSS breakpoints (`1024px`, `900px`, `640px`,
  `480px`, and short-height landscape mobile) in `frontend/index.html` and
  fixed `601px–900px` workspace/panel grid stacking and control wrapping across
  tablet and mobile viewports (#1348).
- Python dependency extraction no longer reports standard library modules such
  as `datetime` as third-party packages, and it now finds every package in
  `import a, b`. Both lists feed the vulnerability lookup.
- Hardened API, timeout, provider, and `localStorage` persistence error handling
  in `frontend/index.html` and `frontend/security-utils.js` (`parseJsonSafely`,
  `safeStorageGetJson`, `safeStorageSetJson`, `classifyApiError`,
  `readApiErrorPayload`) so failures log actionable warnings, produce consistent
  UI-safe messages, and never crash or leak raw internals (#1343).
- Collaboration sync failures and unexpected WebSocket disconnects in
  `frontend/index.html` now surface a **Retry Sync** button (`#collabRetryBtn`)
  and preserve pending local edits across reconnects instead of overwriting the
  editor on `session_state` (#1406).
- History entries now encode the stored language label before it is inserted
  into the dashboard list. A crafted `language` value sent to `POST /history/`
  could previously run script in the page on load (#1842).
- Collaboration websocket no longer drops the connection on an invalid JSON or
  binary frame or when a message handler raises: the client gets a fixed
  `error` message instead (no exception text) and the details go to the server
  log. `broadcast` now drops a dead socket on any send failure, not only
  `RuntimeError`, and logs the session and client id, so a reconnect over a
  half-open old tab no longer fails.
- Multi-line `BUG_PATTERNS` (`String Concatenation in Loop`, `Missing __init__`,
  `Callback Hell`) now fire correctly. `run_bug_detection` previously matched
  each regex against a single line, which silently killed patterns that span
  multiple lines; multi-line patterns are now matched against the full source.
- Tightened the `Missing __init__` regex (`[^:]*` → `[^:\n]*`) so the class
  header stays on a single line and classes that do define `__init__` are not
  flagged once multi-line matching is enabled.
- `POST /analyze/zip/` no longer decompresses a member before checking its
  size. The 2 MB per-file and 5 MB total limits were applied after the whole
  member had been expanded in memory, so a 60 KB archive could make the server
  allocate 40 MB and a 10 MB one several gigabytes. The limits are now checked
  against the declared size first and the read is capped. Password-protected,
  corrupt and unsupported-compression members are listed in `skipped_files`
  instead of failing the request with a 500.
- `/debugging/` and `/analyze/` no longer answer 500 for ordinary Python. Any
  function containing `global` / `nonlocal`, a `{**mapping}` dict display, a
  keyword-only lambda or a `match` statement crashed the AST analyzer with
  `AttributeError: ... has no attribute '_fields'`, and a long expression chain
  (`a + b + c + ...`) crashed it with `RecursionError`. The analyzers now walk
  the tree iteratively and only follow AST nodes, and an analyzer failure is
  logged while the regex findings are still returned.
- `Semicolon After Loop` and `Malformed For-Loop` no longer report well-formed
  loops in C++, Java, JavaScript and TypeScript. A loop header containing a call
  (`for (auto it = v.begin(); it != v.end(); ++it)`), a `for...of` / `for...in`
  over a call result, and the `while (...);` that ends a `do` loop were all
  flagged as errors. Both rules now match the header's parentheses instead of
  using a regex, which also covers headers split over several lines and ignores
  loops inside comments and strings.
- The web app now calls the API of the server that serves it. When no API URL
  was saved, the page used `http://localhost:8000` unless it was opened from
  disk, so the hosted app (and any self-hosted one) first sent its requests to
  the visitor's own machine and only switched to the hosted API after that
  failed. A page served from `/app` now defaults to its own origin.
- `GET /admin/audit-logs` no longer answers 500 once a share has been deleted.
  `DELETE /share/{token}` stored a plain sentence (including the share token)
  in the audit entry's `details`, which the listing then failed to parse as
  JSON. Share deletions are now recorded through `record_audit` like every
  other audited action, and the listing returns existing non-JSON `details` as
  `{"message": ...}` instead of failing.
- Accounts scheduled for deletion are now actually erased. `POST
  /user/data-purge` marks the account as pending deletion and promises erasure
  after 30 days, but nothing ever called `erase_expired_user_data`; the
  scheduler now runs it every hour. The user's share links are deleted with
  the account, both by that job and by `DELETE /admin/users/{id}`: they used
  to stay publicly readable, and on a database that enforces foreign keys
  (PostgreSQL) the leftover rows made the deletion fail.
- Weekly digest: a stored history record whose result is not shaped like a
  full analysis (a list, `null` sections from a single-mode run, a non-numeric
  score) no longer raises and ends the job for every subscriber; such records
  are read tolerantly and a failure for one subscriber is logged while the
  rest are still sent. Values taken from stored results are HTML-escaped in
  the email, the "Open QyverixAI" link follows `DIGEST_BASE_URL` instead of
  always pointing at the hosted demo, and `SMTP_PORT=465` now connects with
  implicit TLS instead of hanging until the timeout.

### Fixed
- Improved database service error handling: safer idempotent schema migrations,
  soft-fail invalid FTS search queries to an empty result, and structured
  logging before re-raising unexpected SQLite failures.

### Security
- Hardened authentication against token replay: access tokens now carry a
  unique `jti`, and revoked tokens (e.g. after logout) are rejected via a
  server-side denylist until they expire.
- Audit-log entries redact sensitive fields (passwords, tokens, secrets, API
  keys) before they are persisted.
- Prevent resource exhaustion by adding size constraints (max_length=200) and truncation rules on search query parameter q in GET /history/search.

## [3.0.0] - 2026-06-06

### Added
- Initial public release of QyverixAI.
- Code analysis features for explain, debug, and improve workflows.
- Frontend and backend integration with local history, share links, and file upload support.
- API endpoints for explanation, debugging, suggestions, analysis, and share.
- Documentation and contribution guidance for open source contributors.

### Fixed
- N/A

### Security
- N/A
