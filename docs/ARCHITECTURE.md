# Architecture — AI Developer Assistant

## Overview

AI Developer Assistant is an open-source tool that helps developers
understand code, detect bugs, and get plain-English explanations.
It uses a rule-based engine for fast analysis and optionally connects
to an LLM (like OpenAI or Groq) for deeper insights.

> **New since v1:** AI Chat, Live Collaboration, ZIP Analysis, Streaming Analysis, expanded multi-language rule engine.

---

## System Architecture

```mermaid
flowchart TD
    A[User - Browser] -->|Pastes code or uploads ZIP| B[Static Frontend\nindex.html + CSS/JS assets]
    B -->|HTTP POST /analyze/| C[FastAPI Backend\nPort 8000]
    C --> D{Analysis Mode}
    D -->|Rule-based| E[Rule Engine\ncode_assistant.py]
    D -->|LLM mode| F[AI Provider Layer\nai_provider.py]
    F --> G[OpenAI / Groq / Ollama]
    E --> H[Response JSON]
    E -->|Detected import names| K[NVD CVE lookup]
    K --> H
    B -->|Explicit click: package coordinates only| L[OSV.dev batch lookup]
    L -->|Advisories or explicit service error| B
    G --> H
    H -->|Returns results| B
    C <--> I[SQLAlchemy Database\nSQLite default · configurable URL]
    C --> J[Docker / Render\nDeployment]
```

---

## Request Flow

1. User pastes code into the editor in the browser
2. Frontend sends a `POST` request to `/analyze/` on the FastAPI backend
3. Backend decides: use rule-based engine or LLM based on config
4. Result is returned as JSON and rendered in the UI

---

## Layers Explained

### 1. Frontend
- **Entry point:** `frontend/index.html`
- Plain HTML + Vanilla JavaScript (no framework), with linked CSS and JavaScript assets
- Sends code to backend via `fetch()` API
- Renders results: Plain-English breakdown, suggestions, code fixes
- The Community section requests profiles through the backend `/github/contributors` proxy, which paginates GitHub's commit-contributor endpoint, caches results server-side, and sorts profiles alphabetically without contribution ranking.

### 2. FastAPI Backend
- **File:** `main.py`
- Runs on port `8000`
- Handles routing, auth middleware, and API responses
- Connects frontend to the analysis engine and database

### 3. Rule-Based Engine
- **File:** `code_assistant.py`
- Rule-based checks and Python AST analysis; no LLM API key is required
- Best-effort CVE enrichment can send detected package names (not source code) to NVD; the lookup can return broad matches because imports do not identify installed versions
- Dependency inventory also supports a separate, user-triggered OSV.dev lookup (`POST /analyze/dependencies/audit`) for exact npm/PyPI versions. It sends package name, version, and ecosystem only, and reports OSV failures as unavailable rather than a clean audit.
- Detects common bugs, anti-patterns, and style issues

### 4. LLM Abstraction Layer
- **File:** `ai_provider.py`
- Optional — only used when an API key is configured
- Supports OpenAI, Groq, and Ollama
- Provides deeper analysis and natural language explanations

### 5. Database
- **Technology:** SQLAlchemy, SQLite by default; PostgreSQL can be selected with `DATABASE_URL`
- Stores user auth, share links, and analysis history

### 6. Deployment
- Supports **Docker** (via `Dockerfile`)
- Also deployable on **Render** (cloud hosting)

### 7. AST Analyzer
- **File:** `ast_analyzer.py`
- Provides deeper Python code analysis using the AST
- Helps detect syntax, flow, and pattern issues beyond surface-level matching

### 8. Authentication / Security
- **Files:** `security.py`, `token_denylist.py`
- Handles JWT creation, verification, and route authorization
- `token_denylist.py` revokes logged-out tokens by storing JWT `jti` values until expiry

### 9. Live Collaboration
- **File:** `collaboration.py`
- Manages WebSocket rooms, session state, live code sync, cursor presence, and comments
- Enables real-time multi-user collaboration over `/ws/{session_id}`

### 10. Community automation
- `.github/workflows/community-greetings.yml` uses GitHub search to post a deduplicated welcome when no earlier issue/PR of that type is found for the author, and thanks contributors after merges. Search may be eventually consistent; the greeting does not claim complete contributor history. It does not check out or execute PR code.
- `.github/workflows/stale.yml` applies a stale label and requests an update; it does not automatically close issues or PRs due to inactivity.

---

## Key Files for New Contributors

| File | Purpose |
|------|---------|
| `main.py` | FastAPI app entry point |
| `code_assistant.py` | Rule-based analysis engine |
| `ai_provider.py` | LLM provider abstraction |
| `frontend/index.html` | Frontend entry point |
| `requirements.txt` | Python dependencies |
| `Dockerfile` | Container setup |
| `ast_analyzer.py` | Deep Python AST analysis |
| `security.py` | JWT auth helpers and route protection |
| `sanitize.py` | Input sanitization for code and language hints |
| `token_denylist.py` | JWT logout revocation store |
| `collaboration.py` | WebSocket room state and live collaboration |
| `sbom.py` | Dependency manifest parsing and CycloneDX output |
| `middleware.py` | Request middleware for auth, security, and observability |
| `observability.py` | Metrics, logging, and health instrumentation |
| `README.md` | Setup and usage guide |

---

## Rule-Based vs LLM Mode

| | Rule-Based | LLM Mode |
|---|---|---|
| Speed | Fast | Slower |
| Requires API key | No | Yes |
| Core rule-based results need an LLM provider | No | Yes |
| Analysis depth | Pattern matching | Deep reasoning |
| Languages supported | 7 | Any |

---

## Contributing

New to the project? Start here:
1. Read `README.md` for setup instructions
2. Look at `code_assistant.py` to understand how rules work
3. Check open issues labeled `good first issue`
4. See `CONTRIBUTING.md` for PR guidelines
