<div align="center">

<img src="./assets/logo-dark.svg" alt="QyverixAI" width="280">

# QyverixAI

**Understand code. Find the bug. Keep your secrets.**

[![CI](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/ci.yml)
[![Frontend checks](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/frontend-checks.yml/badge.svg)](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/frontend-checks.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/imDarshanGK/AI-dev-assistant/blob/main/LICENSE)
[![GitHub stars](https://img.shields.io/github/stars/imDarshanGK/AI-dev-assistant?style=flat)](https://github.com/imDarshanGK/AI-dev-assistant/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/imDarshanGK/AI-dev-assistant?style=flat)](https://github.com/imDarshanGK/AI-dev-assistant/network/members)
[![Open issues](https://img.shields.io/github/issues/imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/issues)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](https://github.com/imDarshanGK/AI-dev-assistant/blob/main/CONTRIBUTING.md)
[![Discord](https://img.shields.io/badge/Discord-join%20community-5865F2?logo=discord&logoColor=white)](https://discord.gg/jKft6jyAP)

[Live demo](https://qyverixai.onrender.com) ·
[API docs](https://qyverixai.onrender.com/docs) ·
[Contributing](https://github.com/imDarshanGK/AI-dev-assistant/blob/main/CONTRIBUTING.md) ·
[Discord](https://discord.gg/jKft6jyAP)

</div>

## What is QyverixAI?

QyverixAI is an open-source AI developer assistant for understanding, debugging,
and improving code. It combines a fast rule-based engine with optional LLM
analysis, and runs as a FastAPI backend with a dependency-free browser frontend.

The project is designed to be useful without sending code to a third-party
service: rule-based analysis works locally, and optional integrations are
explicitly configured.

## Features

- **Code analysis** — detect bugs and anti-patterns across supported languages
- **Fix Lab** — run Python or JavaScript in the browser and compare fixes
- **Plain-English explanations** — understand findings and next steps
- **Secret Shield** — identify and redact possible credentials before analysis
- **Trace Translator** — turn stack traces into actionable guidance
- **Project review** — inspect ZIP uploads, dependencies, and export CycloneDX SBOMs
- **AI chat** — optional provider-backed assistance
- **History and sharing** — save, revisit, and share analysis results
- **Live collaboration** — sync code and presence through WebSockets
- **VS Code extension** — use the assistant from your editor

> Secret Shield is pattern-based and can miss secrets. It does not inspect
> uploaded files or replace dedicated secret-scanning tools.

## Quick start

### Docker

Docker is the quickest reproducible setup:

```bash
git clone https://github.com/imDarshanGK/AI-dev-assistant.git
cd AI-dev-assistant
cp .env.example .env
docker compose up --build
```

Open <http://localhost:8000/app/>. The API documentation is available at
<http://localhost:8000/docs>.

### Run locally

Requirements:

- Python 3.11 or newer
- Node.js 22 only for frontend checks and end-to-end tests
- `libmagic` for file-type validation

Create and activate a virtual environment, install dependencies, and start
the API:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
cd backend
uvicorn app.main:app --reload
```

Then open <http://localhost:8000/app/>.

On Debian or Ubuntu, install `libmagic` before starting the backend:

```bash
sudo apt-get update
sudo apt-get install -y libmagic1 libmagic-dev
```

## Configuration

Copy `.env.example` to `.env` and adjust settings as needed. The defaults run
the rule-based engine without requiring an external LLM.

Important options include:

| Variable | Purpose |
|---|---|
| `AI_PROVIDER` | Analysis provider selection |
| `LLM_ENABLED` | Enable optional LLM-backed analysis |
| `LLM_API_KEY` | Provider API key; keep this secret |
| `DATABASE_URL` | SQLAlchemy database URL |
| `JWT_SECRET` | Secret used to sign authentication tokens |
| `RATE_LIMIT_PER_MINUTE` | API request rate limit |

Never commit `.env`, API keys, passwords, or tokens. See
[`.env.example`](.env.example) for the complete configuration.

## Health Probes

The API exposes liveness and readiness endpoints under `/healthz/` for
container orchestration and monitoring.

### 1. Liveness — `/healthz/live`

Checks whether the application process can respond to HTTP requests.

- Returns `200 OK` when the process is responding.
- Does not check database connectivity or other external dependencies.
- A database outage does not affect the liveness result.

Example:

```bash
curl -i http://localhost:8000/healthz/live
```

Expected response:

```json
{
  "status": "ok"
}
```

Use this endpoint for Kubernetes liveness probes. It should not be used
to determine whether the application is ready to serve user traffic.

### 2. Readiness — `/healthz/ready`

Checks whether critical application dependencies are available.
Currently, the database is checked by executing `SELECT 1`.

Example:

```bash
curl -i http://localhost:8000/healthz/ready
```

When the database is reachable, the endpoint returns `200 OK`:

```json
{
  "status": "ok",
  "checks": {
    "database": {
      "ok": true,
      "elapsed_ms": 2.45
    }
  }
}
```

When the database check fails, it returns `503 Service Unavailable`:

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

### 3. Important Edge Cases and Caveats

- **Database unavailable:** Readiness returns `503`, while liveness can
  continue returning `200` if the application process is responsive.
- **Database errors:** The readiness response includes a sanitised error
  summary containing the exception type and first line of its message.
- **Error length:** Database error summaries are limited to 200 characters.
- **Empty error messages:** An exception without a message is represented
  using `no detail`.
- **Multiline errors:** Only the first line of the exception message is
  included in the response.
- **Timing:** The `elapsed_ms` field reports the database check duration
  in milliseconds. It is not a guaranteed timeout value.
- **Metrics:** Health probe metrics are emitted only when metrics are
  enabled through the application's metrics configuration.
- **Dependency scope:** Readiness currently checks the database. Other
  dependencies are not automatically checked.

**Note:** The database check relies on the SQLAlchemy engine connection
and pool configuration. The `timeout_seconds` argument in the helper
does not currently enforce a separate timeout.

### 4. Logging Diagnostics — `/healthz/log-levels`

An additional diagnostic endpoint returns the effective logging levels
for backend components.

```bash
curl http://localhost:8000/healthz/log-levels
```

This endpoint is excluded from the public OpenAPI schema. Logging levels
are configured at application startup, so changing their environment
variables requires a process restart.

## Project structure

| Path | Purpose |
|---|---|
| [`backend/app/`](backend/app/) | FastAPI application, routers, services, and security |
| [`backend/tests/`](backend/tests/) | Backend unit and integration tests |
| [`frontend/`](frontend/) | Browser application and frontend tests |
| [`vscode-extension/`](vscode-extension/) | VS Code extension |
| [`deploy/`](deploy/) | Deployment and monitoring examples |
| [`docs/`](docs/) | Architecture and feature documentation |

## Development

Run backend checks:

```bash
python -m pytest backend/tests -q
python -m ruff check backend/app --select E,F,W --ignore E501
python -m flake8 backend/app
black --check backend/
isort --check-only backend/
```

Run frontend checks:

```bash
cd frontend
npm ci
npm run lint
npm run test:static
npx playwright install --with-deps chromium
npm run test:e2e
```

The frontend is served directly by FastAPI in development and Docker. It does
not require a separate frontend build step.

## Contributing

Contributions are welcome at every level. Please:

1. Read [CONTRIBUTING.md](CONTRIBUTING.md).
2. Search existing issues and discussion before starting.
3. Create a focused branch for your change.
4. Add or update tests for behavior changes.
5. Run the relevant checks before opening a pull request.
6. Keep the PR description clear about what changed and why.

Good first contributions include documentation fixes, test coverage,
accessibility improvements, and small analysis patterns.

## Open-source governance

- [Code of Conduct](CODE_OF_CONDUCT.md)
- [Security policy](SECURITY.md)
- [Support](SUPPORT.md)
- [Roadmap](ROADMAP.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Changelog](docs/CHANGELOG.md)

## License

QyverixAI is available under the [MIT License](LICENSE).

<div align="center">

Made openly with contributors around the world.

</div>
