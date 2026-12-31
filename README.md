<div align="center">

<img src="./assets/logo-dark.svg" alt="QyverixAI" width="300"/>

<br/>
<br/>

<h3>Debug. Understand. Ship faster.</h3>

<p>An open-source AI-powered developer assistant that detects bugs, explains code in plain English,<br/>gives actionable improvement suggestions, and now supports project-wide analysis, AI chat, and live multi-user collaboration.</p>

<br/>

[![CI](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/imDarshanGK/AI-dev-assistant/actions)
[![codecov](https://codecov.io/gh/imDarshanGK/AI-dev-assistant/graph/badge.svg)](https://codecov.io/gh/imDarshanGK/AI-dev-assistant)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://python.org)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)
[![Open Source](https://img.shields.io/badge/Open%20Source-Project-4A9DFF?logo=github&logoColor=white)](https://github.com/imDarshanGK/AI-dev-assistant)
[![Docker](https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white)](Dockerfile)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-supported-4169E1?logo=postgresql&logoColor=white)](docker-compose.yml)
[![Pydantic](https://img.shields.io/badge/Pydantic-v2-E92063?logo=pydantic&logoColor=white)](https://docs.pydantic.dev)
[![Code style: Black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![Ruff](https://img.shields.io/badge/lint-ruff-D7FF64?logo=ruff&logoColor=black)](https://github.com/astral-sh/ruff)
[![Open Issues](https://img.shields.io/github/issues/imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/issues)
[![Stars](https://img.shields.io/github/stars/imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/stargazers)
[![Forks](https://img.shields.io/github/forks/imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/network/members)
[![Contributors](https://img.shields.io/github/contributors/imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/graphs/contributors)
[![Last Commit](https://img.shields.io/github/last-commit/imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/commits/main)
[![Discord](https://img.shields.io/badge/Discord-Join%20Community-5865F2?logo=discord&logoColor=white)](https://discord.com/invite/jKft6jyAP)

<br/>

**[Live Demo](https://qyverixai.onrender.com)** &nbsp;·&nbsp; **[API Docs](https://qyverixai.onrender.com/docs)** &nbsp;·&nbsp; **[Architecture](docs/ARCHITECTURE.md)** &nbsp;·&nbsp; **[Changelog](docs/CHANGELOG.md)** &nbsp;·&nbsp; **[Contributing Guide](CONTRIBUTING.md)** &nbsp;·&nbsp; **[Good First Issues](https://github.com/imDarshanGK/AI-dev-assistant/labels/good%20first%20issue)**

Read the release history and notable changes in the project changelog: **[docs/CHANGELOG.md](docs/CHANGELOG.md)**.

<br/>

> **Open source contributors** -- Welcome! Read [CONTRIBUTING.md](CONTRIBUTING.md) for setup, then explore an issue or propose a small improvement.

</div>

---

## What is QyverixAI?

QyverixAI is a code analysis workspace. Paste any code - or drop a whole project as a `.zip` - and get this back instantly:

| | What you get |
|---|---|
| **Explain** | Language detection, plain-English summary, complexity estimate, function and class inventory |
| **Debug** | Rule-based checks across supported languages (plus AST-based deep analysis for Python), with line numbers, snippets, and fix suggestions |
| **Improve** | Documentation gaps, error handling, testing, type safety - plus a 0-100 quality score, letter grade A–F, and a before/after diff view |
| **Project Mode** | Upload a `.zip` for a score across up to 20 source files, a pinned dependency inventory, and a CycloneDX SBOM |
| **Ask AI** | Chat about your specific code - answered by an LLM when configured, or a rule-based fallback when not |
| **Collaborate Live** | Open a shared session and edit code, see teammates' cursors, and leave comments together in real time over WebSockets |

No account or LLM API key is required for rule-based analysis. Dependency CVE enrichment may send detected package names to NVD when dependencies are found; it does not send source code. Fully open source. An optional account unlocks server-side synced history and favorites across devices.

---

## Preview

![QyverixAI Preview](assets/preview.png)

---

## Features

| Feature | Detail |
|---|---|
| **Static Analysis** | Rule-based checks across supported languages, with Python AST analysis for additional structural findings |

| **Project / ZIP Analysis** | `POST /analyze/zip/` analyzes up to 20 source files in an archive and returns an aggregate score, per-file results, and supported dependency manifests |
| **CycloneDX SBOM Export** | Project ZIP analysis reads resolved versions from `package-lock.json` and exact `==` pins from `requirements.txt`, then offers a CycloneDX 1.5 SBOM download |
| **On-Demand Vulnerability Check** | After the user clicks, `POST /analyze/dependencies/audit` sends only exact npm/PyPI package coordinates to OSV.dev; source code is not sent, and service failures are reported rather than shown as a clean result |
| **Streaming Analysis (SSE)** | `GET/POST /analyze/stream` streams explanation → debugging → suggestions as they complete, instead of waiting for the full response |
| **Live Collaboration (WebSocket)** | `WS /ws/{session_id}` — multiple users join a session, see each other's presence (name + colour), live code sync, and shared inline comments |
| **AI Chat Assistant** | Ask follow-up questions about your code at `/chat` - uses your configured LLM if enabled, otherwise a built-in rule-based fallback |
| **Full Analysis Endpoint** | One call - explain + debug + improve combined, with timing metrics |
| **Quality Score & Diff View** | 0–100 score with letter grade A–F, prioritised suggestions, and a rendered before/after diff for each fix |
| **Optional Accounts** | Signup/login/logout at `/auth/*` with JWT sessions — logout revokes the token via a server-side denylist so it can't be replayed |
| **Anonymous History** | `/history/` lets unauthenticated users save, search, and delete analysis entries without creating an account |
| **Synced History & Favorites** | Logged-in users get `/user/history` and `/user/favorites`, synced across devices |
| **File Upload Validation** | `/upload/validate` checks extension, blocks executables, and verifies real MIME type (not just the file extension) before accepting a file |
| **Share Links** | Generate a short-lived URL for any analysis and send it to teammates - expires after 7 days |
| **GitHub Action PR Bot** | Drop-in workflow (`.github/workflows/pr-analysis.yml`) that analyzes changed files and comments the results directly on the pull request |
| **Secret Scanning in CI** | Every push/PR is scanned with Gitleaks; see [SECURITY.md](SECURITY.md) for the remediation steps if one is ever caught |
| **System / Dark / Light Themes** | Persisted preference; System follows the operating system and updates when its color scheme changes |
| **Live Editor Status** | Character, line, and cursor position indicators |
| **Command Palette** | Search and run editor actions with `Ctrl/⌘+K` |
| **Guided Onboarding** | First-run tour with a persistent skip choice |
| **Download Results** | Export full report as `.txt` |
| **LLM-Ready** | Plug in OpenAI, Groq, Ollama, or any OpenAI-compatible provider via env vars - with retry/backoff and graceful fallback to rule-based mode |
| **Response Caching** | In-memory cache layer for `/analyze/` responses to cut repeat-analysis latency |
| **Rate Limiting** | Configurable per-IP requests/minute |
| **Observability** | `/healthz/live`, `/healthz/ready`, and Prometheus-format `/metrics` - see [Observability](#observability) below |
| **API Connection Diagnostics** | Configure the API URL in the UI; startup checks stay quiet, while manual Ping reports response time and database readiness |
| **Swagger Docs** | Interactive API docs at `/docs` |
| **Gzip Compression** | Automatic response compression |
| **VS Code Extension** | In-editor analysis via a TypeScript extension (`v0.1.0`) that talks to the same API - see [`vscode-extension/`](vscode-extension/) |

### Languages and patterns

| Language | Patterns detected |
|---|---|
| **Python** | ZeroDivisionError, bare except, eval/exec, mutable defaults, hardcoded secrets, wildcard imports, global variables, string concat in loops, comparison to `None`, assert in production, incomplete assignment, float equality - **plus** AST-based unused imports, unused arguments, and dead code |
| **JavaScript** | `var` usage, loose equality, `console.log` left in, unhandled promises, `innerHTML` XSS, `setTimeout` with a string, async/await without try/catch, unsafe `window.location` assignment, prototype pollution risk, eval usage |
| **TypeScript** | `any` type, unhandled promises, `innerHTML` XSS, `setTimeout` with a string, async/await without try/catch, unsafe `window.location` assignment, prototype pollution risk, `var` usage, `console.log` left in |
| **Java** | Null pointer risk, raw generic types, overly broad `catch (Exception)`, `System.exit()` inside a library, incomplete assignment, float equality |
| **C++** | Memory leaks, unsafe `gets`/`scanf`, `using namespace std`, `void main()`, dangling pointer return, vector unsigned underflow, `malloc` in C++, missing header guard, incomplete assignment, float equality |
| **PHP** | Deprecated `mysql_*` functions, reflected XSS, `extract()` misuse, variable variables (`$$var`), `@`-suppressed errors |
| **Rust** | `unwrap()` overuse, `unsafe` blocks, `panic!()` usage, `expect()` overuse, excessive `.clone()` |
| **Swift / Kotlin** | Auto-detected for explanation and suggestions today; dedicated bug-pattern checks are not written yet. Check the live issue tracker before starting work. |

---

## Quick Start

### Prerequisites

- **Python**: 3.11 or 3.12
- **Package Manager**: `pip` and `npm`
- **Node.js**: v22 (used by frontend CI and browser tests)
- **Browser**: A modern browser (Chrome, Firefox, Edge, Safari)
- **Database**: SQLite by default; PostgreSQL can be configured with `DATABASE_URL`


### Step-by-Step Local Setup


### 1 - Clone the Repository

```bash
git clone https://github.com/imDarshanGK/AI-dev-assistant.git
cd AI-dev-assistant
cp .env.example .env
```

### 2 - Run the backend

```bash
# Navigate to backend directory
cd backend

#(Optional) Create and activate a virtual environment
python -m venv venv
#On Windows:
#venv\Scripts\activate
#On Linux/macOS:
#source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Start the FastAPI server
uvicorn app.main:app --reload
```
### Environment variables

Edit the root `.env` file before starting the backend if you need non-default settings.

Important variables:
- `JWT_SECRET`
- `DATABASE_URL`
- `RATE_LIMIT_PER_MINUTE`
- `LLM_API_KEY` (optional)

The app can still run without external AI providers when `LLM_ENABLED=false`. Accounts, history, favorites, and live collaboration all work without `LLM_API_KEY` too - only `/chat` upgrades from rule-based to LLM-backed when a key is set.

| Endpoint | URL |
|---|---|
| API root | http://localhost:8000/ |
| Interactive docs | http://localhost:8000/docs |
| Health check | http://localhost:8000/health |
| Liveness probe | http://localhost:8000/healthz/live |
| Readiness probe | http://localhost:8000/healthz/ready |
| Prometheus metrics | http://localhost:8000/metrics |
| Signup | http://localhost:8000/auth/signup |
| Login | http://localhost:8000/auth/login |
| Current user | http://localhost:8000/auth/me |
| Logout | http://localhost:8000/auth/logout |

The full endpoint list - including project ZIP analysis, AI chat, and live collaboration - is in [API Reference](#api-reference) below.


### Run the Frontend

The frontend is a static HTML/CSS/JavaScript application. It does not require npm installation or a separate development server.

**Option 1: Open directly in your browser**

Open `frontend/index.html` in your browser.

**Option 2: Serve using Docker Compose**

If you're running the application using Docker Compose, the frontend is automatically served through Nginx.

Open:

```text
http://localhost:3000
```

Make sure the backend is running at `http://localhost:8000`.

Set the API URL field to `http://localhost:8000` and click **Ping** to verify the connection.

> Note: The `frontend` directory also contains npm-based static and Playwright tests. See the [Running Tests](#running-tests) section for instructions on running them.

---

## API Reference

All endpoints accept `POST` with `Content-Type: application/json` unless noted otherwise.

**Request body**
```json
{ "code": "your code here", "language": "python" }
```

`language` is optional - the engine auto-detects it from the code.

---

### `POST /explanation/`

Returns a plain-English breakdown of the code.

```json
{
  "language": "Python",
  "summary": "A short Python snippet (5 lines) that performs a focused task.",
  "key_points": [
    "Written in Python — 5 non-blank lines of code.",
    "Defines 1 function: calculate.",
    "Contains conditional logic — branching control flow."
  ],
  "complexity": "Beginner",
  "line_count": 6,
  "function_count": 1,
  "class_count": 0
}
```
#### Edge Cases

- If `language` is omitted, the service automatically detects the programming language from the submitted code.
- If the language cannot be confidently identified, the response falls back to `"Unknown"` while still generating an explanation.
- Code without functions or classes still receives a plain-English summary and basic code statistics.
- Recursive functions may be identified and reflected in the generated key points.
- The reported complexity is an estimated difficulty level based on the analyzed code structure and should not be interpreted as a runtime performance measurement.
---

### `POST /debugging/`

Returns detected issues with line numbers, code snippets, and fix suggestions. For Python, this also includes AST-based findings (unused imports, unused arguments, dead code).

```json
{
  "issues": [
    {
      "type": "ZeroDivisionError",
      "line": 2,
      "description": "Potential division by zero - divisor may be 0 at runtime.",
      "suggestion": "Guard the divisor: if b == 0: return None",
      "severity": "error",
      "code_snippet": "result = a / b"
    }
  ],
  "summary": "Found 1 issue: 1 error, 0 warnings, 0 info.",
  "clean": false,
  "error_count": 1,
  "warning_count": 0,
  "info_count": 0
}
```
#### AST Analyzer Edge Cases

- If the submitted Python code contains a syntax error, the analyzer returns a syntax error issue instead of crashing.
- Code with no detectable AST issues is treated as clean and returns no AST-based findings.
- Wildcard imports (`from module import *`) are excluded from unused import detection.
- Parameters named `self`, `cls`, or prefixed with `_` are ignored during unused argument detection.
- Deep nesting warnings are generated only when the nesting depth exceeds three levels.
---

### `POST /suggestions/`

Returns improvement suggestions with a quality score and letter grade.

```json
{
  "suggestions": [
    {
      "category": "Documentation",
      "description": "Less than 10% of lines are comments. Add docstrings.",
      "example": "\"\"\"Calculate the area of a circle given radius r.\"\"\"",
      "priority": "medium"
    }
  ],
  "overall_score": 72,
  "grade": "B",
  "next_step": "Good work. Address the medium-priority items next."
}
```

---

### `POST /analyze/`

All three analyses in one response with timing. Cached - repeat requests with identical code return `X-Cache: HIT` instead of `MISS`.

```json
{
  "provider": "rule-based",
  "model": "qyverix-engine-v3",
  "explanation": { "...": "..." },
  "debugging":   { "...": "..." },
  "suggestions": { "...": "..." },
  "analysis_time_ms": 1.84
}
```

---

### `GET /analyze/stream` and `POST /analyze/stream`

Server-Sent Events stream. Emits `explanation`, `debugging`, and `suggestions` events as each section finishes, followed by a `done` event with timing - useful for showing partial results immediately instead of waiting for the full analysis. The `GET` variant takes `code`/`language` as query parameters.

---

### `POST /analyze/zip/`

Upload a `.zip` (multipart form, field name `file`) for an aggregated report across up to 20 recognized source files, with a 5MB source limit and 10MB compressed-upload limit. The endpoint also inventories pinned dependencies from `package-lock.json` and `requirements.txt` and returns a CycloneDX 1.5 SBOM when those manifests contain resolved versions. `requirements.txt` entries are included only when pinned with `==`; ranges are not resolved. Unsafe paths, unsupported file types, and oversized archives are reported in `skipped_files`.

The response includes `dependencies` with package, version, ecosystem, and manifest path. `cyclonedx_sbom` is the generated CycloneDX document, or `null` when no exact package versions are found.

```json
{
  "provider": "rule-based",
  "model": "qyverix-engine-v3",
  "file_count": 4,
  "total_size_bytes": 18230,
  "overall_project_score": 81,
  "grade": "B",
  "summary": "Analyzed 4 file(s). Skipped 1 file(s). Overall project score: 81/100.",
  "files": [
    { "filename": "src/main.py", "language": "Python", "size_bytes": 4096, "analysis": { "...": "..." } }
  ],
  "skipped_files": ["README.md (unsupported file type)"],
  "analysis_time_ms": 22.4
}
```

---

### `POST /analyze/dependencies/audit`

Optional on-demand check against OSV.dev. The frontend calls this only after
the user clicks the audit button. Submit 1–500 exact package coordinates from
the supported `npm` or `PyPI` ecosystems; only package name, version, and
ecosystem are forwarded to OSV.dev, never source code. The backend uses
bounded batches and returns `503` if OSV.dev is unavailable, rather than
reporting an empty/clean audit.

```json
{
  "dependencies": [
    { "name": "requests", "version": "2.32.3", "ecosystem": "PyPI" }
  ]
}
```

The response contains the number of coordinates checked, the number of
advisories returned, and per-package advisory details.

---

### `WS /ws/{session_id}`

Real-time collaboration room. Connect to `/collaboration/ws/{session_id}`; `name` is an optional query parameter (up to 40 characters). If omitted, blank, or whitespace-only, the participant is named `Anonymous`. For example, connect to `/collaboration/ws/demo-room?name=Alice`.

On connection, the server assigns a short client ID and a colour, then sends the new participant a `session_state` containing `sessionId`, `clientId`, current `code`, `language`, `version`, `comments`, and the room's connected `users` (including the new participant). It then broadcasts `presence_update` with the current users to everyone in that room.

Client ? server message types: `ping`, `code_update`, `cursor_update`, `comment_added`. Server ? client message types: `session_state`, `presence_update`, `pong`, plus broadcasts of the above as other users act. The room is held in memory and is deleted automatically once every participant disconnects - there is no persistence between sessions today.

Each `session_id` has its own in-memory room: code, comments, and presence updates stay within that room. Other participants receive `presence_update` when someone joins or leaves. When the last participant disconnects, the room is removed; a later connection to the same ID starts with empty code, version `0`, no comments, and only the new participant. Room state does not survive a server restart.

#### Presence Sync Edge Cases

- A `presence_update` event is broadcast whenever a participant joins or leaves the collaboration session.
- Newly connected participants receive the current session state, including the active participants already in the room.
- Presence information exists only while the collaboration room is active and is not persisted between sessions.
- When the last participant disconnects, the collaboration room is automatically removed from memory.


---

### `POST /chat` and `POST /chat/message`

Ask a follow-up question about a piece of code. `POST /chat` returns a simple `{ "response": "..." }`. `POST /chat/message` additionally accepts a `level` (`beginner`/`intermediate`/`expert`) and returns which engine answered.

```json
// POST /chat/message
{ "message": "Why is line 2 risky?", "code": "result = a / b", "level": "beginner" }
```

```json
{
  "provider": "rule-based",
  "model": "qyverix-engine-v3",
  "mode": "ready+chat_fallback",
  "reply": "Line 2 divides by `b` without checking it isn't zero first..."
}
```

When `LLM_ENABLED=true` and the configured provider responds successfully, `mode` becomes `"live-llm"` instead.

---

#### Error Tracking Service Edge Cases

- If `SENTRY_DSN` is missing, empty, or contains an invalid value, error tracking is skipped and the application continues running normally.
- Only DSNs beginning with `https://` or `http://` are accepted. Invalid DSNs are rejected and a warning is logged.
- `SENTRY_TRACES_SAMPLE_RATE` values outside the valid `0.0–1.0` range are automatically clamped to the nearest valid value before initialization.
- If the `sentry_sdk` package is unavailable or initialization fails for any reason, the failure is logged as a warning and the application continues without error tracking.
- Initialization failures never prevent the application from starting or handling requests normally.

### `POST /share/` and `GET /share/{token}`

Create a share link for a saved analysis, then load it back by token for seven days after creation.

`POST /share/` accepts `{ "code": "...", "result": { ... } }` and returns `{ "token": "short_id" }`.

`GET /share/{token}` returns the saved `{ code, result, created_at }` payload or `404` if the share is missing or expired.

---

### `POST /history/`, `GET /history/`, `GET /history/search`, `DELETE /history/{entry_id}`

Anonymous, server-backed history. No login required - useful for the frontend's "Query History" panel without needing an account.

#### List history, pagination, and sorting

`GET /history/` returns a page of history summaries in `items`. The `meta`
object reports the total number of entries before pagination and the
applied pagination and sort parameters.

| Query parameter | Default | Accepted values |
|---|---:|---|
| `limit` | `20` | Integer from `1` to `100` |
| `offset` | `0` | Integer greater than or equal to `0` |
| `sort_by` | `timestamp` | `timestamp`, `score`, `issue_count`, or `id` |
| `order` | `desc` | `asc` or `desc` |

Invalid values return `422`. Entries with equal sort values are ordered by
`id` descending.

For example, with three saved entries scored 95, 80, and 40, this request
selects the second entry in descending score order:

```http
GET /history/?limit=1&offset=1&sort_by=score&order=desc
```

```json
{
  "items": [
    {
      "id": 2,
      "code_hash": "d0d81208cd840c655a51ecdbfaa9871ea9487f77d7e458a5c111f6dbb769fddb",
      "language": "Python",
      "score": 80,
      "issue_count": 0,
      "timestamp": "2026-12-18 16:55:57",
      "code_preview": "def rank(): return 'middle'"
    }
  ],
  "meta": {
    "total": 3,
    "limit": 1,
    "offset": 1,
    "sort_by": "score",
    "order": "desc"
  }
}
```

#### Empty search results and missing entries

Searching for a value that does not match any saved entry is successful and
returns an empty JSON array:

```http
GET /history/search?q=not-present-1269
```

```http
HTTP/1.1 200 OK
Content-Type: application/json

[]
```

Requesting or deleting an entry ID that does not exist returns `404` with the
same detail response:

```http
GET /history/999999
```

```http
HTTP/1.1 404 Not Found
Content-Type: application/json

{"detail":"History entry not found."}
```

`DELETE /history/999999` returns the same status and response body.

---

### `GET/POST/DELETE /user/history` and `GET/POST/DELETE /user/favorites`

Same idea as `/history/`, but tied to a logged-in user (`Authorization: Bearer <jwt>` from `/auth/login`) so history and favorites sync across devices instead of staying local to one browser.

---

### `POST /auth/signup`, `POST /auth/login`, `GET /auth/me`, `POST /auth/logout`

Standard JWT auth. `logout` records the token's `jti` in a server-side, TTL-bounded denylist (`backend/app/token_denylist.py`) so a logged-out token can't be replayed even though its signature and expiry are still technically valid. The denylist is in-memory and per-process today.

---

### `POST /upload/validate`

Multipart upload (field name `file`). Validates file extension, blocks executable types (`.exe`, `.sh`, `.dll`, …), and checks the *actual* MIME type of the bytes - not just the filename - before the file is accepted for analysis.

```bash
curl -F "file=@app.py" http://localhost:8000/upload/validate
```

---

### `POST /subscribe/` and `POST /subscribe/unsubscribe`

Subscribe an email to the weekly digest, or unsubscribe (also available as `GET /subscribe/unsubscribe?...`). Full flow documented in [docs/SUBSCRIPTION_GUIDE.md](docs/SUBSCRIPTION_GUIDE.md).

#### Scheduler Service Edge Cases

- If the digest feature is disabled (`DIGEST_ENABLED=false`), the scheduled weekly job is skipped.
- If there are no active subscribers, the scheduler exits without sending emails.
- Subscribers with no available digest data are skipped without affecting other deliveries.
- Subscribers with invalid email addresses or missing unsubscribe tokens are skipped.
- If a digest email fails to send, the failure is logged and processing continues for the remaining subscribers.
- If an unexpected error occurs during a scheduler run, it is logged and recorded in the job metrics. The database session is closed during cleanup.
- Duplicate scheduler jobs are prevented if the weekly digest job has already been registered.
- The weekly digest job is scheduled for Sunday at 08:00, using the scheduler's configured timezone.
- The scheduler updates its last-run timestamp and execution duration when a job finishes.
- Digest email delivery requires `DIGEST_ENABLED=true` and a configured `SMTP_HOST`.
- Digest email delivery returns `False` if the digest feature is disabled or the SMTP host is not configured.
- SMTP connections use a 30-second timeout. STARTTLS is initiated when the configured SMTP port is 587.
- SMTP delivery failures are logged and recorded in email metrics.


---

## Project Structure

```
AI-dev-assistant/
├── assets/
│   ├── icon.svg
│   └── logo-dark.svg
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py                   # FastAPI app, middleware, router registration
│   │   ├── config.py                 # Settings (env-driven)
│   │   ├── database.py               # SQLAlchemy engine/session
│   │   ├── models.py                 # ORM models — User, SharedSnippet, etc.
│   │   ├── schemas.py                # Pydantic v2 request/response models
│   │   ├── schema_validators.py
│   │   ├── security.py               # JWT auth helpers
│   │   ├── sanitize.py               # Input sanitization for code/language fields
│   │   ├── token_denylist.py         # JWT jti revocation store (logout)
│   │   ├── middleware.py             # Rate limiting, request middleware
│   │   ├── observability.py          # Request metrics instrumentation
│   │   ├── routers/
│   │   │   ├── analyze.py            # POST /analyze/, /analyze/stream, /analyze/zip/
│   │   │   ├── debugging.py          # POST /debugging/
│   │   │   ├── explanation.py        # POST /explanation/
│   │   │   ├── suggestions.py        # POST /suggestions/
│   │   │   ├── auth.py               # /auth/signup, /login, /me, /logout
│   │   │   ├── chat.py               # /chat, /chat/message
│   │   │   ├── collaboration.py      # WS /ws/{session_id} — live collaboration
│   │   │   ├── history.py            # Anonymous history endpoints
│   │   │   ├── user_data.py          # Authenticated history + favorites
│   │   │   ├── share.py              # Share-link creation/retrieval
│   │   │   ├── subscribe.py          # Weekly digest subscribe/unsubscribe
│   │   │   ├── upload_file.py        # File upload validation
│   │   │   ├── health.py             # /healthz/live, /healthz/ready
│   │   │   └── metrics.py            # /metrics (Prometheus)
│   │   ├── services/
│   │   │   ├── code_assistant.py     # Rule-based analysis and dependency extraction
│   │   │   ├── ast_analyzer.py       # AST-based deep analysis for Python
│   │   │   ├── sbom.py               # Dependency manifest parsing and CycloneDX output
│   │   │   ├── ai_provider.py        # Optional LLM abstraction layer
│   │   │   ├── llm_analysis.py       # LLM-backed chat/analysis client
│   │   │   ├── cache.py              # In-memory response cache
│   │   │   ├── database.py           # Async DB helpers for history
│   │   │   ├── email_service.py      # Digest email sending
│   │   │   ├── scheduler.py          # APScheduler jobs (weekly digest)
│   │   │   ├── error_tracking.py
│   │   │   └── line_utils.py
│   │   └── utils/
│   │       ├── file_validator.py     # Extension + real MIME type validation
│   │       └── upload_config.py
│   └── tests/                        # 20+ test files — endpoints, AST, auth, cache,
│                                      # collaboration WS, sanitization, share, zip DoS, etc.
├── frontend/
│   ├── index.html                    # Complete UI actually served — self-contained
│   ├── script.js                     # Modular copy of client logic, not loaded by index.html
│   ├── style.css                     # Modular copy of styles, not loaded by index.html
│   ├── security-utils.js             # Escaping/sanitization helpers, unit-tested directly
│   ├── playwright.config.js
│   └── tests/                        # Node test-runner security tests + Playwright e2e
├── vscode-extension/
│   ├── src/extension.ts              # In-editor analysis extension (v0.1.0)
│   ├── RELEASES.md                   # Versioning/release policy for the project
│   └── CHANGELOG.md
├── docs/
│   ├── ARCHITECTURE.md
│   ├── CHANGELOG.md
│   ├── CORS_INTEGRATION_GUIDE.md
│   ├── SECURITY_MANUAL_TEST_CHECKLIST.md
│   ├── SUBSCRIPTION_GUIDE.md
│   └── admin.md
├── deploy/
│   ├── k8s/deployment.example.yaml
│   └── prometheus/scrape-config.example.yaml
├── tests/                            # Root-level integration tests (separate from backend/tests/)
│   ├── test_api_integration.py
│   └── test_line_references.py
├── screenshots/
│   └── demo.png
├── .github/
│   └── workflows/
│       ├── ci.yml                    # Tests + Ruff lint + Gitleaks secret scan
│       ├── backend-tests.yml
│       ├── frontend-checks.yml       # HTML validation, link checking
│       ├── check-large-files.yml
│       ├── pr-analysis.yml           # Auto-comments on PRs using the rule engine
│       ├── schema-tests.yml
│       ├── community-greetings.yml   # First-time and merged PR greetings
│       └── stale.yml
├── .env.example
├── pyproject.toml                    # Black + isort config
├── Dockerfile
├── docker-compose.yml
├── render.yaml
├── SECURITY.md                       # Secret-leak remediation policy
├── CONTRIBUTING.md
└── README.md
```

---

## Running Tests

```bash
cd backend
pytest -v
```

Backend tests live in `backend/tests/` (endpoints, every supported language, individual bug patterns, AST analysis, authentication + logout/denylist, file upload validation, security sanitization payloads, history/favorites, share links, ZIP-bomb/DoS handling, health/metrics probes, and the collaboration WebSocket) plus a smaller root-level `tests/` folder for integration checks.

### Frontend security tests

Requires **Node.js 18+ and npm**. Start in the **repository root** (`AI-dev-assistant`, not `backend` or `frontend`):

```bash
npm --prefix frontend/tests test
```

On Windows PowerShell, use `npm.cmd` if the execution policy blocks `npm.ps1`; no policy change is needed:

```powershell
npm.cmd --prefix frontend/tests test
```

This runs `security-utils.test.mjs` and `render-security.test.mjs` with Node's built-in test runner, covering XSS/injection handling and simulated rendering for `frontend/security-utils.js`. No `npm install`, browser download, running backend, environment file, or API key is required. Test payloads are bundled in `frontend/tests/helpers.mjs`; there are no fixtures to generate or download.

A passing run exits with code **0** and ends with a summary showing **82 tests passed, 0 failed** (the count may grow as tests are added). Output formatting varies by Node version; look for `pass 82` and `fail 0`, or their TAP equivalents. In PowerShell, `$LASTEXITCODE` immediately after the command should be `0`.

### Other frontend checks and Playwright

The static checks are separate. From the repository root:

```bash
npm --prefix frontend run test:static
```

The Playwright browser suite requires the frontend dev dependencies, Chromium, and the backend dependencies from the local setup above. Ensure the backend's Python environment is active (or its Python executable is on `PATH`). From the repository root:

```bash
cd frontend
npm install
npx playwright install chromium
npm run test:e2e
```

In PowerShell, use `npm.cmd` and `npx.cmd` for those commands if script execution is blocked. Playwright uses the checked-in fixtures in `frontend/tests/fixtures/`; no fixture-generation step is needed. Its config starts the backend with `python -m uvicorn` on `127.0.0.1:8000`, or reuses an existing healthy server there for local runs, and loads the frontend at `/app/`. These browser and backend setup steps apply only to Playwright, not the security unit suite above.

The current frontend CI workflow checks HTML and local links; it does not run the security unit suite or Playwright suite. See [CI workflows](#tech-stack) for the configured checks.

---

## Deployment

### Render - recommended, free tier

1. Fork this repository
2. Go to [render.com](https://render.com) → New Web Service
3. Connect your fork - `render.yaml` configures everything automatically
4. Add environment variable: `PYTHON_VERSION` = `3.12.0`
5. Click Deploy - your app goes live at `https://your-service.onrender.com`

> **Note:** The free tier sleeps after 15 minutes of inactivity. The first request after sleep takes 30-60 seconds to wake up. This is expected.

---
## Docker Compose - Full Local Dev Environment

Run the complete stack (backend + frontend + PostgreSQL) with a single command.

## 🌱 Good First Issues

New to QyverixAI? Start with an issue currently labeled `good first issue` or `help wanted`. Availability changes; if no suitable issue is open, ask a maintainer before beginning a larger change.

### Find beginner-friendly issues

- ⭐ Good First Issues:
  https://github.com/imDarshanGK/AI-dev-assistant/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22

- 🛠️ Help Wanted:
  https://github.com/imDarshanGK/AI-dev-assistant/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22

### How to claim an issue

1. Browse the available issues.
2. Read the issue description carefully.
3. Comment on the issue to express your interest.
4. Wait for a maintainer to assign or acknowledge your request (if required).
5. Fork the repository and create a new branch.
6. Make your changes and test them.
7. Submit a Pull Request referencing the issue number.

## Community Hub

The Community section provides:

- Every available public profile from GitHub's paginated commit-contributor endpoint, displayed alphabetically without activity counts or inferred achievement badges. Profiles appear automatically after GitHub records a contributor; the endpoint does not represent every kind of community work.
- The contributor feed uses a looping horizontal rail that pauses on hover, keyboard focus, or the motion control. It remains static and horizontally scrollable when reduced motion is enabled.

The GitHub contributor request is unauthenticated and subject to GitHub's public API rate limits.

The greeting workflow posts deduplicated welcomes when GitHub search finds no earlier issue/PR of that type from the author, and thanks contributors when a PR is merged. Search can be eventually consistent, so greetings do not claim a complete contributor history. The workflow uses only GitHub metadata and does not execute pull-request code. The stale workflow may label inactive work for maintainer review but never closes issues or PRs based only on age.

### Prerequisites
- [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/) installed

### 1. Clone the repo
```bash
git clone https://github.com/imDarshanGK/AI-dev-assistant.git
cd AI-dev-assistant
```

### 2. Set up environment variables
```bash
cp .env.example .env
```
Open `.env` and fill in the required values (see [Configuration](#configuration-reference)).
The bundled backend uses SQLite by default. To use the separate Compose PostgreSQL service, install a PostgreSQL driver in your backend image and set a matching `DATABASE_URL`. Compose configures that service with:
- **User:** `postgres`
- **Password:** `postgres`
- **Database:** `aidevdb`

### 3. Start all services
```bash
docker compose up --build
```

This starts three services:

| Service  | URL                        | Description              |
|----------|----------------------------|--------------------------|
| Frontend | http://localhost:3000      | Nginx-served UI          |
| Backend  | http://localhost:8000      | FastAPI + rule-based engine |
| Database | localhost:5432             | PostgreSQL 16            |

The backend includes a health check - wait for the log line `Application startup complete` before sending requests.

### 4. Verify everything is running
```bash
# Check all containers are up
docker compose ps

# Hit the health endpoint
curl http://localhost:8000/healthz/ready
```

You should see `{"status": "ok"}` (or a `degraded` breakdown if the DB isn't ready yet).

### 5. Open the app
Navigate to **http://localhost:3000**, set the API URL to `http://localhost:8000`, click **Ping** to confirm the green Connected status, then paste any code and click **Analyze Code**.

### Troubleshoot deployment

| Symptom | What to check |
|---|---|
| Compose reports a missing `.env` file | Run `cp .env.example .env` from the repository root on a fresh checkout. If you already have a `.env`, check it against the template without overwriting it. Run `docker compose config --quiet` to validate the configuration. |
| `/healthz/live` returns `200`, but `/healthz/ready` returns `503` | Check the `database` entry in the readiness response. With the default SQLite settings, check the database file path and write permissions. If you configured PostgreSQL, inspect `docker compose logs db backend` and verify that `DATABASE_URL` uses `db:5432` inside Compose or the published host port from a host-run backend. |
| The backend exits with a missing PostgreSQL driver, such as `psycopg` | A PostgreSQL URL selects a driver that needs to be installed in the backend image. Restore the SQLite URL from `.env.example` to use the bundled image, or rebuild your backend with the driver named in your PostgreSQL URL. |
| Docker cannot connect to its daemon, or a container exits during startup | Make sure the Docker engine is running and `docker info` can reach it. Once connected, use `docker compose ps -a` and `docker compose logs backend` to find the startup error. Release host ports 3000, 8000, or 5432 if Docker reports an address already in use. |
| A hosted release exits before the app can respond | Read the build and runtime logs and compare the deployment environment with `.env.example`. Check that `DATABASE_URL` points to a database the deployed service can reach. Use `/healthz/live` and `/healthz/ready` separately to distinguish process startup from dependency readiness. |

### Stop containers
```bash
docker compose down
```

To also remove the database volume (wipes all stored data):
```bash
docker compose down -v
```

## Observability

QyverixAI exposes operational endpoints designed for container orchestration and Prometheus scraping.

### Health probes

| Endpoint | Purpose | Behaviour |
|---|---|---|
| `GET /healthz/live` | Liveness probe | Returns `200` while the process can answer HTTP. Does **not** check external dependencies - Kubernetes restarts the container on failure, so this must never depend on recoverable backends. |
| `GET /healthz/ready` | Readiness probe | Returns `200` only when every dependency check (currently: database) passes. Returns `503` with a per-check breakdown otherwise. Kubernetes removes the pod from service load balancers on failure but does **not** restart it. |
| `GET /health` | Legacy combined check | Retained for backward compatibility with anything already pointing at it. |

Example response from `/healthz/ready` when degraded:

```json
{
  "status": "degraded",
  "checks": {
    "database": {
      "ok": false,
      "elapsed_ms": 2003.41,
      "error": "OperationalError: connection refused"
    }
  }
}
```

A ready-to-copy Kubernetes manifest with probes wired up lives at [`deploy/k8s/deployment.example.yaml`](deploy/k8s/deployment.example.yaml).

### Prometheus metrics

`GET /metrics` exposes the Prometheus exposition format. Metric families:

| Metric | Type | Labels | Description |
|---|---|---|---|
| `qyverixai_http_requests_total` | Counter | `method`, `endpoint`, `status_code` | Total requests processed. |
| `qyverixai_http_request_duration_seconds` | Histogram | `method`, `endpoint` | Request latency. Buckets: 5ms → 30s. |
| `qyverixai_http_requests_in_progress` | Gauge | `method`, `endpoint` | Concurrent in-flight requests. |
| `qyverixai_http_request_exceptions_total` | Counter | `method`, `endpoint`, `exception_type` | Unhandled exceptions raised during request handling. |
| `qyverixai_app_info` | Gauge | `version`, `ai_provider` | Static identity, always `1`. |
| `qyverixai_suggestions_per_response` | Histogram | None | Distribution of rule-based improvement suggestion counts generated per successful `run_suggestions` call. |

The `endpoint` label is the matched **route template** (e.g. `/share/{token}`), not the raw URL - this keeps label cardinality bounded as IDs flow through the system. The `/metrics` endpoint itself is excluded from observation to prevent a scrape feedback loop.

A drop-in Prometheus scrape config is provided at [`deploy/prometheus/scrape-config.example.yaml`](deploy/prometheus/scrape-config.example.yaml).

#### AI provider latency alerting

The `qyverixai_llm_provider_request_duration_seconds`
histogram records individual AI provider HTTP attempts,
including failed attempts and retries, labelled by provider.

Prometheus evaluates average and p95 latency over a
five-minute window using the supplied
[alert rules](deploy/prometheus/provider-latency.rules.yaml).

| Severity | Average latency | p95 latency | Duration |
|---|---|---|---|
| Warning | > 5 seconds | > 10 seconds | 5 minutes |
| Critical | > 15 seconds | > 25 seconds | 5 minutes |

Either latency threshold can trigger an alert. At least
10 observed attempts within the evaluation window are
required to reduce low-traffic noise.

To enable notifications:

1. Deploy Prometheus with the supplied rule file.
2. Configure Alertmanager using
   [the example configuration](deploy/prometheus/alertmanager.example.yaml).
3. Replace the placeholder webhook URLs with your
   monitoring and on-call notification endpoints.
4. Enable the Alertmanager target in the Prometheus
   scrape configuration.

Warning alerts should be investigated by the operations
team. Critical alerts should be escalated to the on-call
operator. Check provider availability, timeout rates,
retry activity, and fallback options.

Critical alerts inhibit warning notifications for the
same provider. Thresholds are example defaults and
should be tuned for deployment-specific latency targets.

#### Configuration

| Variable | Default | Description |
|---|---|---|
| `METRICS_ENABLED` | `true` | Set to `false` to disable `/metrics` and skip the middleware entirely. |
| `METRICS_AUTH_TOKEN` | - | Optional bearer token. When set, scrapers must send `Authorization: Bearer <token>`. |
| `PROMETHEUS_MULTIPROC_DIR` | - | Set when running `uvicorn --workers N > 1` so scrapes aggregate across workers. The directory must exist and be writable. |

---

## Optional LLM Integration

Rule-based code analysis does not require an LLM provider. Best-effort CVE enrichment uses NVD for detected import names when dependencies are present; internet access is needed for those results, and import-based matches may be broad because source imports do not identify installed versions. To enable richer AI-powered analysis and a live AI chat at `/chat`, add these environment variables:

```env
LLM_ENABLED=true
LLM_API_KEY=your-key-here
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o-mini
LLM_TIMEOUT_SECONDS=30
```

Compatible with **OpenAI**, **Groq** (free tier), **Together AI**, **Ollama** (local, free), and any OpenAI-compatible endpoint.

> Never commit API keys. Use environment variables or your host's secrets manager. CI also runs Gitleaks secret scanning on every push and PR - see [SECURITY.md](SECURITY.md) for what to do if one ever slips through.

### Provider Reliability
The backend includes built-in resilience for LLM requests:
- **Exponential Backoff**: Automatic retries on timeouts and connection failures.
- **Rate Limit Handling**: Pauses and retries on HTTP 429 Rate Limit responses.
- **Graceful Fallback**: Preserves offline/rule-based features seamlessly if the LLM provider becomes fully unavailable - `/chat` and `/analyze/` keep answering even when the LLM is down.

---

## Configuration Reference

| Variable | Default | Description |
|---|---|---|
| `JWT_SECRET` | - | Signing secret for auth session tokens. Required for `/auth/*` and `/user/*` endpoints. |
| `DATABASE_URL` | SQLite file | Connection string for history, favorites, auth, and share storage. Use a PostgreSQL URL in production. |
| `RATE_LIMIT_PER_MINUTE` | `30` | Max requests per IP per minute |
| `LLM_ENABLED` | `false` | Enable LLM provider for `/analyze/` and `/chat` |
| `LLM_API_KEY` | - | API key for your LLM provider |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | LLM base URL |
| `LLM_MODEL` | `gpt-4o-mini` | Model name |
| `LLM_TIMEOUT_SECONDS` | `30` | Request timeout in seconds |
| `METRICS_ENABLED` | `true` | Enable `/metrics` — see [Observability](#observability) |
| `METRICS_AUTH_TOKEN` | - | Optional bearer token to protect `/metrics` |

Copy `.env.example` to `.env` and fill in values as needed.

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend | FastAPI 0.115+, Pydantic v2, Python 3.12 |
| Real-time | Native WebSockets (`fastapi.WebSocket`) for live collaboration, Server-Sent Events for streaming analysis |
| Database / ORM | SQLAlchemy 2.0+, SQLite (default) or PostgreSQL, `aiosqlite` for async access |
| Auth | PyJWT for session tokens, in-memory `jti` denylist for logout/revocation |
| Background jobs | APScheduler (weekly digest emails) |
| File validation | `python-magic` for real MIME-type sniffing |
| Metrics | `prometheus-client` |
| Frontend | HTML5, CSS3, Vanilla JS — single self-contained `index.html`, no build step |
| Frontend testing | Node's built-in test runner (XSS/injection regression tests) + Playwright e2e |
| Editor extension | TypeScript (VS Code extension API) |
| Backend testing | Pytest, pytest-asyncio, FastAPI TestClient |
| Linting / formatting | Ruff, Black, isort |
| Security | Gitleaks secret scanning in CI |
| Deployment | Docker, Docker Compose, Render, Kubernetes-ready |
| CI | 8 GitHub Actions workflows: `ci.yml` (tests + lint + secret scan), `backend-tests.yml`, `frontend-checks.yml`, `check-large-files.yml`, `pr-analysis.yml` (PR bot), `schema-tests.yml`, `stale.yml` (label only), `community-greetings.yml` |

---

## Contributing

QyverixAI is an open source project for developers who want faster code understanding, debugging, and quality improvements.

```bash
# 1. Fork the repo on GitHub
# 2. Clone your fork
git clone https://github.com/YOUR_USERNAME/AI-dev-assistant.git

# 3. Create a branch
git checkout -b feat/your-feature-name

# 4. Install and test
cd backend && pip install -r requirements.txt
pytest -v   # all tests must pass

# 5. Push and open a pull request
```

Read the full workflow, code standards, and pattern guide in [CONTRIBUTING.md](CONTRIBUTING.md). The architecture overview is in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

Browse the [current open issues](https://github.com/imDarshanGK/AI-dev-assistant/issues) and choose work that is actually available. Roadmap ideas are not maintainer-approved issues.

---

## Roadmap

- [x] Rule-based code explanation engine
- [x] Rule-based bug detection across supported languages, plus Python AST checks
- [x] AST-based deep analysis for Python (unused imports/arguments, dead code)
- [x] Improvement suggestions with quality score, letter grade A-F, and diff view
- [x] Full-analysis combined endpoint with timing metrics
- [x] Streaming analysis via Server-Sent Events
- [x] Multi-file / project-wide analysis via ZIP upload
- [x] AI chat assistant with LLM + rule-based fallback
- [x] Real-time multi-user collaboration over WebSockets
- [x] Optional accounts with logout/token revocation and server-synced history and favorites
- [x] Anonymous, no-login history
- [x] Share links with 7-day expiry
- [x] File upload with real MIME-type validation
- [x] In-memory response caching
- [x] Rate limiting per IP - configurable
- [x] Gzip compression middleware
- [x] System / light / dark theme, responsive community UI, file upload, drag-and-drop, local history, favorites, download
- [x] LLM provider abstraction layer - OpenAI, Groq, Ollama compatible
- [x] Health probes and Prometheus metrics for production deployments
- [x] GitHub Action that comments analysis results on pull requests
- [x] Secret scanning in CI (Gitleaks)
- [x] VS Code extension (functional, v0.1.0 - Marketplace publishing still pending)
- [x] CI matrix - Python 3.11 + 3.12, plus dedicated backend/frontend/schema workflows
- [x] Horizontally looping, alphabetically presented GitHub contributor profiles
- [x] Structured issue forms and least-privilege, deduplicated community greetings
- [x] Inactivity labeling without automatic age-based issue or PR closure
- [ ] Bug-detection patterns for Swift and Kotlin
- [ ] Inline editor annotations (highlight buggy lines directly in the code editor)
- [ ] Per-function complexity breakdown
- [ ] Duplicate / copy-paste code detector
- [ ] Quality-score trend chart from history
- [ ] Persistent (not just in-memory) collaboration rooms
- [ ] `qyverix` CLI / pre-commit hook for local + CI use without a server

---

## License

MIT © [Darshan G K](https://github.com/imDarshanGK)

---

<div align="center">

<br/>

**[Star this repo](https://github.com/imDarshanGK/AI-dev-assistant)** &nbsp;·&nbsp;
**[Report a bug](https://github.com/imDarshanGK/AI-dev-assistant/issues/new?template=bug_report.yml)** &nbsp;·&nbsp;
**[Request a feature](https://github.com/imDarshanGK/AI-dev-assistant/issues/new?template=feature_request.yml)**

<br/>

Built for the open source community


### Validation Check 

- **Backend API:** Open http://localhost:8000/docs in your browser to confirm the working of backend(server) of the application.
- **Frontend API:** Open http://localhost:3000 (or the ports outputted in your terminal) to verify that the interface is running.


###Common Pitfalls
- **Virtual Environment Inaactive:** If dependencies fail to install or `uvicorn` is not working then make sure there is a proper virtual environment set up

-**Missing `.env` File:** If the backend throws configuration or database errors make sure that `.env` is imported from `.env.example`.

-**Port Conflicts:** Ensure ports 8000 and 3000 are free to use.

</div>
