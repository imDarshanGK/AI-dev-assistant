<div align="center">

<img src="./assets/logo-dark.svg" alt="QyverixAI" width="280"/>

**Find the bug. Understand why. Keep your secrets.**

[![CI](https://github.com/imDarshanGK/AI-dev-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/imDarshanGK/AI-dev-assistant/actions)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

[Live demo](https://qyverixai.onrender.com) · [API docs](https://qyverixai.onrender.com/docs) · [Discord](https://discord.com/invite/jKft6jyAP)

</div>

## What it does

- **Fix Lab** (`/app/lab.html`) runs Python and JavaScript in your browser, explains the error and checks your fix against expected output.
- **Explain, debug and improve** code. Rule-based analysis works by default.
- **Secret Shield** warns about keys and passwords in the editor, in your browser, and can redact them before analysis. It is pattern-based, so it can miss secrets, and it does not check uploaded files.
- **Trace Translator** turns a stack trace into plain advice and selects the failing line.
- **Before and after** shows which lines changed since you saved a copy.
- **Project review** for ZIP uploads, including dependency checks and SBOM export.
- **AI chat, live collaboration, history and sharing.**
- **VS Code extension** in [`vscode-extension/`](vscode-extension/).

## Quick start

```bash
git clone https://github.com/imDarshanGK/AI-dev-assistant.git
cd AI-dev-assistant
cp .env.example .env
docker compose up --build
```

Without Docker:

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open the app at <http://localhost:8000/app/> and the API documentation at
<http://localhost:8000/docs>.

## Open source

QyverixAI is open source under the [MIT License](LICENSE). Contributions are
welcome:

1. Fork the repository and create a focused feature or fix branch.
2. Make your changes and add tests for behavior that changes.
3. Run the relevant backend and frontend checks locally.
4. Open a pull request with a clear summary and test results.

Please read [CONTRIBUTING.md](CONTRIBUTING.md) and follow the
[Code of Conduct](CODE_OF_CONDUCT.md).

## Project layout

| Folder | Contents |
| --- | --- |
| `backend/` | FastAPI app and tests |
| `frontend/` | Web interface |
| `vscode-extension/` | Editor extension |
| `deploy/`, `docs/` | Deployment examples and guides |

## Contributing

Comment `/assign` on an open issue to take it (up to 3 at a time), and `/unassign` to release it.
Start with a [good first issue](https://github.com/imDarshanGK/AI-dev-assistant/labels/good%20first%20issue) and read [CONTRIBUTING.md](CONTRIBUTING.md).

## More

[Roadmap](ROADMAP.md) · [Support](SUPPORT.md) · [Architecture](docs/ARCHITECTURE.md) · [Changelog](docs/CHANGELOG.md) · [Security](SECURITY.md) · [Code of conduct](CODE_OF_CONDUCT.md)

[![Contributors](https://contrib.rocks/image?repo=imDarshanGK/AI-dev-assistant)](https://github.com/imDarshanGK/AI-dev-assistant/graphs/contributors)

## License

[MIT](LICENSE)
