<div align="center">

<img src="./assets/logo-dark.svg" alt="QyverixAI logo" width="300">

### Understand code. Find the bug. Keep your secrets.

An open-source developer assistant that explains, debugs and improves your code.<br>
**No AI key needed.** Connect an LLM only if you want to.

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)
![JavaScript](https://img.shields.io/badge/Frontend-JavaScript-F7DF1E?logo=javascript&logoColor=black)
![TypeScript](https://img.shields.io/badge/Extension-TypeScript-3178C6?logo=typescript&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/ORM-SQLAlchemy-D71F00?logo=sqlalchemy&logoColor=white)
![Docker](https://img.shields.io/badge/Deploy-Docker-2496ED?logo=docker&logoColor=white)
![pytest](https://img.shields.io/badge/Tests-pytest-0A9EDC?logo=pytest&logoColor=white)
![Playwright](https://img.shields.io/badge/E2E-Playwright-2EAD33)
![Architecture](https://img.shields.io/badge/Architecture-REST_%2B_WebSocket-E66A00)
![SBOM](https://img.shields.io/badge/SBOM-CycloneDX-6f42c1)
<br>
[![CI](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/ci.yml)
[![Frontend checks](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/frontend-checks.yml/badge.svg)](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/frontend-checks.yml)
[![License](https://img.shields.io/github/license/imDarshanGK/AI-dev-assistant)](LICENSE)
<br>
[![GitHub stars](https://img.shields.io/github/stars/imDarshanGK/AI-dev-assistant?style=social)](https://github.com/imDarshanGK/AI-dev-assistant/stargazers)
[![Forks](https://img.shields.io/github/forks/imDarshanGK/AI-dev-assistant?style=flat)](https://github.com/imDarshanGK/AI-dev-assistant/network/members)
[![Contributors](https://img.shields.io/github/contributors/imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/graphs/contributors)
[![Issues](https://img.shields.io/github/issues/imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/issues)
[![Last commit](https://img.shields.io/github/last-commit/imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/commits/main)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)](CONTRIBUTING.md)
[![Discord](https://img.shields.io/badge/Discord-join-5865F2?logo=discord&logoColor=white)](https://discord.gg/jKft6jyAP)

<a href="https://qyverixai.onrender.com"><img src="https://img.shields.io/badge/Live%20Demo-5b2eea?style=for-the-badge" alt="Live Demo"></a>
<a href="#quick-start"><img src="https://img.shields.io/badge/Quick%20Start-146c46?style=for-the-badge" alt="Quick Start"></a>
<a href="https://qyverixai.onrender.com/docs"><img src="https://img.shields.io/badge/API%20Docs-1f6f8b?style=for-the-badge" alt="API Docs"></a>
<a href="https://github.com/imDarshanGK/AI-dev-assistant/issues/new?template=bug_report.yml"><img src="https://img.shields.io/badge/Report%20a%20Bug-c4264b?style=for-the-badge" alt="Report a Bug"></a>
<a href="https://github.com/imDarshanGK/AI-dev-assistant/issues/new?template=feature_request.yml"><img src="https://img.shields.io/badge/Request%20a%20Feature-8f5b00?style=for-the-badge" alt="Request a Feature"></a>
<a href="#contributing"><img src="https://img.shields.io/badge/Contribute-333a56?style=for-the-badge" alt="Contribute"></a>

</div>

---

- [Useful links](#useful-links)
- [See it work](#see-it-work)
- [Features](#features)
- [How it works](#how-it-works)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Testing](#testing)
- [Contributing](#contributing)

## Useful links

| I want to | Go to |
| --- | --- |
| 🚀 **Try it** | [Live demo](https://qyverixai.onrender.com) · [API playground](https://qyverixai.onrender.com/docs) · [VS Code extension](vscode-extension/README.md) |
| 🌱 **Start contributing** | [Good first issues](https://github.com/imDarshanGK/AI-dev-assistant/labels/good%20first%20issue) · [Help wanted](https://github.com/imDarshanGK/AI-dev-assistant/labels/help%20wanted) · [Contributing guide](CONTRIBUTING.md) · [Learning guide](LEARN.md) |
| 🧭 **Follow the project** | [Roadmap](ROADMAP.md) · [Changelog](docs/CHANGELOG.md) · [Pull requests](https://github.com/imDarshanGK/AI-dev-assistant/pulls) · [Build status](https://github.com/imDarshanGK/AI-dev-assistant/actions) |
| 💬 **Get help** | [Discord](https://discord.gg/jKft6jyAP) · [Support](SUPPORT.md) · [Open an issue](https://github.com/imDarshanGK/AI-dev-assistant/issues/new/choose) |
| 🛡️ **Stay safe** | [Security policy](SECURITY.md) · [Manual security checklist](docs/SECURITY_MANUAL_TEST_CHECKLIST.md) · [Delete user data](docs/USER_DATA_DELETION.md) |

<details>
<summary><b>📚 Technical guides</b></summary>

- [Architecture](docs/ARCHITECTURE.md)
- [CORS integration](docs/CORS_INTEGRATION_GUIDE.md)
- [Subscriptions](docs/SUBSCRIPTION_GUIDE.md)
- [Admin](docs/admin.md)
- [Frontend security utilities](docs/FRONTEND_SECURITY_UTILS.md)
- [Style tokens](docs/FRONTEND_STYLE_TOKENS.md)

</details>

## Why QyverixAI?

| 🔍 Find it | 💡 Understand it | 🔒 Keep it safe |
| :---: | :---: | :---: |
| Bugs reported with the line number | Explained in plain English, with a fix | Warns about secrets in the editor before you analyze |

## See it work

You paste this:

```python
def divide(total, count):
    return total / count
```

QyverixAI reports:

```text
Line 2  error  ZeroDivisionError
Potential division by zero: divisor may be 0 at runtime.
Fix: guard the divisor before dividing, or raise ValueError.
```

## Features

| Feature | What you get |
| --- | --- |
| **Explain** | A plain-English summary and key points |
| **Debug** | Likely bugs with line numbers and suggested fixes |
| **Improve** | Suggestions for readability and quality |
| **Secret Shield** | A warning for likely keys and passwords in the editor, with redaction |
| **Project review** | ZIP analysis, dependency checks and CycloneDX SBOM export |
| **Teamwork** | Live collaboration and shareable results |
| **History** | Saved queries and favorites |
| **AI chat** | Optional, with your own provider key |
| **VS Code** | [Extension](vscode-extension/) for your editor |

> The default engine is rule-based and can miss bugs. Secret Shield is pattern-based, does not check uploaded files, and is no substitute for a dedicated secret scanner.

## How it works

```mermaid
flowchart LR
    A[Browser or VS Code] --> B[FastAPI]
    B --> C[Rule-based engine]
    B -. optional .-> D[LLM provider]
    C --> E[Findings and fixes]
    D -.-> E
```

## Quick start

**Docker**

```bash
git clone https://github.com/imDarshanGK/AI-dev-assistant.git
cd AI-dev-assistant
cp .env.example .env
docker compose up --build
```

**Without Docker** (Python 3.11 or newer, and `libmagic`)

```bash
cd AI-dev-assistant
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env
cd backend
python -m uvicorn app.main:app --reload
```

Then open <http://localhost:8000/app/>. In GitHub Codespaces, open port 8000 from the **Ports** tab and add `/app/` to the address.

**Use the API**

```bash
curl -X POST http://localhost:8000/analyze/ \
  -H "Content-Type: application/json" \
  -d '{"code": "def divide(a, b):\n    return a / b", "language": "python"}'
```

## Configuration

Edit `.env`. The full list is in [`.env.example`](.env.example).

| Variable | Purpose |
| --- | --- |
| `LLM_ENABLED` | Turn on optional LLM analysis |
| `LLM_API_KEY` | Your provider key |
| `JWT_SECRET` | Signs login tokens. Set your own in production |
| `RATE_LIMIT_PER_MINUTE` | API request limit |

Never commit `.env`, keys or passwords.

## Health Probes

The API exposes liveness and readiness endpoints under `/healthz/` for container orchestration and monitoring.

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

### 2. Readiness — `/healthz/ready`

Checks database connectivity by executing `SELECT 1`.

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

### 3. Edge Cases and Caveats

- **Database unavailable:** Readiness returns `503`, while liveness can continue returning `200` if the process responds.
- **Database errors:** The response includes the exception type and first line of its message.
- **Error length:** Error summaries are capped at 200 characters.
- **Empty error messages:** The summary uses `no detail`.
- **Multiline errors:** Only the first line is included.
- **Timing:** `elapsed_ms` reports database check duration in milliseconds. It is not a guaranteed timeout.
- **Metrics:** Health metrics are emitted only when metrics are enabled.
- **Dependency scope:** Readiness currently checks the database only.

**Note:** The `timeout_seconds` argument in the database helper does not currently enforce a separate timeout.

### 4. Logging Diagnostics — `/healthz/log-levels`

Returns effective logging levels for backend components.

```bash
curl http://localhost:8000/healthz/log-levels
```

This endpoint is excluded from the public OpenAPI schema. Logging configuration changes require a process restart.

## Audit Service

The audit service (`backend/app/services/audit.py`) records privileged administrative actions as append-only `AuditLog` entries. It validates audit fields, redacts sensitive values from details, and exposes operation metrics when metrics are enabled.

### Recording an audit entry

Use `record_audit()` to create an audit entry:

```python
entry = record_audit(
    db,
    actor=admin_user,
    action="user.role_update",
    target_type="user",
    target_id=42,
    details={
        "old_role": "user",
        "new_role": "admin",
        "api_key": "sensitive-value",
    },
    ip_address="203.0.113.10",
)
db.commit()
```

`record_audit()` calls `db.add()` and `db.flush()`, but does not commit the transaction. The caller is responsible for committing or rolling back the surrounding transaction.

### Input validation and limits

| Field | Requirement |
|---|---|
| `db` | Required database session |
| `actor` | Required; must have a non-boolean ID and a non-empty email |
| `actor.email` | Maximum 320 characters |
| `action` | Required, non-empty string; maximum 100 characters |
| `target_type` | Optional, non-empty string when provided; maximum 64 characters |
| `target_id` | Optional string or integer; maximum 128 characters after conversion |
| `details` | Optional dictionary; maximum 16,384 bytes after JSON serialization |
| `ip_address` | Optional valid IPv4 or IPv6 address; `testclient` is also accepted |

String fields are stripped of surrounding whitespace. Empty or whitespace-only values are rejected.

Additional validation behaviour:

- Boolean values are rejected for `target_id`, even though Python treats booleans as integers.
- Invalid IP addresses and non-string IP values are rejected.
- `details` must be a dictionary when supplied.
- Details must be JSON-serializable. Unsupported objects, `NaN`, and infinity values are rejected.
- The details size limit is measured in serialized UTF-8 bytes, not the original Python object's size.

### Sensitive data redaction

Before serialization, sensitive values in dictionaries and lists are recursively replaced with `***REDACTED***`.

Keys are matched case-insensitively when they contain any of these substrings:

- `password` or `passwd`
- `secret`
- `token`
- `api_key` or `apikey`
- `authorization`
- `credential`

For example, an `api_key` field is redacted before the details are stored.

Avoid placing secrets in audit field names or values outside the `details` payload. The redaction helper specifically processes dictionary keys within `details`.

### Failure handling

The service classifies audit-recording failures using stable reason labels:

| Exception | Reason label |
|---|---|
| `TimeoutError` | `timeout` |
| `IntegrityError` | `integrity_error` |
| `OperationalError` | `persistence_unavailable` |
| Other `SQLAlchemyError` | `persistence_error` |
| `TypeError` or `ValueError` | `serialization_error` |
| Other exceptions | `unexpected_error` |

Failures are logged with the reason, action, actor ID, target type, and exception class. Raw exception messages are not included in the failure log. The original exception is re-raised to the caller.

Because the service only flushes the database session, a later transaction rollback can still prevent the audit entry from being committed.

### Observability and metrics

When `METRICS_ENABLED=true`, the service records:

- `qyverixai_audit_operations_total`: operation count, labelled by operation and status (`success` or `error`).
- `qyverixai_audit_operation_duration_seconds`: operation duration.

The operation label for this service is `record_audit`.

When `METRICS_ENABLED=false`, these metrics are skipped, but audit recording continues normally.

The metrics configuration also controls the `/metrics` endpoint. See `.env.example` for the default setting.

## Testing

```bash
python -m pytest backend/tests -q
cd frontend && npm ci
npm run lint
npm run test:static
npx playwright install --with-deps chromium
npm run test:e2e
```

## Project layout

| Path | Contents |
| --- | --- |
| [`backend/`](backend/) | FastAPI app and tests |
| [`frontend/`](frontend/) | Web app, no build step |
| [`vscode-extension/`](vscode-extension/) | Editor extension |
| [`deploy/`](deploy/) | Deployment and monitoring examples |
| [`docs/`](docs/) | [Architecture](docs/ARCHITECTURE.md) and guides |

## Contributing

New contributors are welcome.

1. Find an [open issue](https://github.com/imDarshanGK/AI-dev-assistant/issues) and comment `/assign` (up to 3 at a time; `/unassign` releases one).
2. Fork the repository and create a branch.
3. Make your change and run the tests.
4. Open a pull request explaining what changed and why.

Read the [contributing guide](CONTRIBUTING.md), [code of conduct](CODE_OF_CONDUCT.md) and [learning guide](LEARN.md).

## Community

[Roadmap](ROADMAP.md) · [Changelog](docs/CHANGELOG.md) · [Support](SUPPORT.md) · [Security policy](SECURITY.md)

Please report security problems privately, as the security policy describes.

## Contributors

Thanks to everyone who has helped build QyverixAI.

## License

[MIT](LICENSE)

---

<div align="center">

**If QyverixAI helps you, [give it a ⭐](https://github.com/imDarshanGK/AI-dev-assistant). It helps others find it.**

[See the features](#features)

</div>