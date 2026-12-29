# Contributing to QyverixAI

Thank you for wanting to contribute! QyverixAI is an open source project and welcomes contributors of all levels — from first-timers to veterans.



### Looking for your first contribution?

Check our **Good First Issues** and **Help Wanted** labels to find beginner-friendly tasks.

Remember to:

- Comment before starting work
- Create a dedicated branch
- Keep your PR focused on one issue

## Quick Start

```bash
# 1. Fork the repo on GitHub
# 2. Clone your fork
git clone https://github.com/YOUR_USERNAME/AI-dev-assistant.git
cd AI-dev-assistant

# 3. Create a feature branch
git checkout -b feat/your-feature-name

# 4. Install backend dependencies
cd backend
pip install -r requirements.txt

# 5. Run tests — all must pass before submitting
pytest -v

# 6. Start the dev server
uvicorn app.main:app --reload
```

---

## Ways to Contribute

### 🐛 Bug Fixes
- Open an issue first if the bug isn't already reported
- Include the code snippet that triggers it + expected vs actual behavior

### ✨ New Bug Detection Patterns
Bug patterns live in `backend/app/services/code_assistant.py` in the `BUG_PATTERNS` list.

Each pattern is a `BugPattern` dataclass:

```python
BugPattern(
    name="Pattern Name",
    pattern=r"regex_to_match",
    description="What the bug is and why it's a problem.",
    suggestion="How to fix it — be specific and actionable.",
    severity="error",        # "error" | "warning" | "info"
    languages=["Python"],    # which languages this applies to
)
```

After adding a pattern, add a test in `backend/tests/test_endpoints.py`:

```python
def test_debug_detects_your_pattern():
    r = client.post("/debugging/", json={"code": "...trigger code...", "language": "python"})
    assert r.status_code == 200
    types = [i["type"] for i in r.json()["issues"]]
    assert "Pattern Name" in types
```

### 💡 New Suggestion Rules
Suggestion logic is in the `run_suggestions()` function in `code_assistant.py`. Add a new `if` block that appends to the `suggestions` list.

### 🎨 Frontend Improvements
The entire frontend is `frontend/index.html` — one self-contained file. No build step, no Node.js required. Just edit and open in your browser.

### 📖 Documentation
- Fix typos, improve clarity, add examples
- Update the README if you add/change a feature
- Add changelog entries for user-facing changes and fixes in `docs/CHANGELOG.md`
- Add docstrings to functions that lack them

### 🧪 Tests
- Add test cases for edge cases
- Improve coverage for existing features
- Parametrize tests where appropriate

---

## Code Standards

- **Python**: Follow PEP 8. Run `ruff check backend/app` before committing.
- **Type hints**: All new Python functions must have type annotations.
- **Docstrings**: All public functions and classes need docstrings.
- **Tests**: Every new feature or bug fix needs a corresponding test.
- **No secrets**: Never commit API keys, passwords, or credentials.

---

## Large Files Policy

CI automatically rejects PRs that contain files larger than **5 MB**. This keeps the repo lean and CI fast.

### What to do if your PR fails

- Check which files triggered the failure in the CI logs
- Remove the oversized files from the commit
- For large assets (screenshots, datasets, binaries), use **Git LFS** or an external hosting service and link to them in the README

### Configure exceptions

If you believe a file legitimately needs to exceed 5 MB (e.g., a bundled model or a large screenshot), add an exception to the check by modifying the comparison in `.github/workflows/check-large-files.yml`.

---

## Code Formatting

CI enforces consistent Python formatting on every pull request using
`black` and `isort`. PRs with improperly formatted code will fail the
`format` check automatically.

### Install the tools

```bash
cd backend
pip install black==26.10.1 isort==5.13.2
```

### Format before every PR

Run both from the repo root:

```bash
black backend/
isort backend/
```

To check without modifying files (mirrors exactly what CI runs):

```bash
black --check backend/
isort --check-only backend/
```

Both tools are pre-configured in `pyproject.toml` at the repo root so
they stay compatible with each other — no manual flag juggling needed.

---

## Pull Request Checklist

Before opening a PR, confirm:

- [ ] `pytest -v` passes (all tests green)
- [ ] `black --check backend/` passes
- [ ] `isort --check-only backend/` passes
- [ ] `ruff check backend/app` passes
- [ ] New feature has at least one test
- [ ] Code has type hints and docstrings
- [ ] README updated if behavior changed
- [ ] `docs/CHANGELOG.md` updated if this PR introduces user-facing changes or fixes
- [ ] Branch is up-to-date with `main`
- [ ] PR description explains *what* and *why*
- [ ] No files exceed 5 MB (checked by CI)

---

## PR Process Examples

To keep the contribution flow consistent, follow these patterns when creating a branch, writing commits, and opening a Pull Request.

### 🌿 Branch Naming

Use a short, descriptive, kebab-case branch name prefixed by the type of change.

| Type | Format | Example |
|------|--------|---------|
| New feature | `feat/<short-description>` | `feat/add-dark-mode-toggle` |
| Bug fix | `fix/<issue-id>-<short-description>` | `fix/142-null-pointer-on-login` |
| Documentation | `docs/<short-description>` | `docs/update-readme-installation` |
| Refactor | `refactor/<short-description>` | `refactor/simplify-auth-service` |
| Tests | `test/<short-description>` | `test/cover-debugging-endpoint` |
| Chore / tooling | `chore/<short-description>` | `chore/bump-fastapi-version` |

```bash
# Create and switch to a new branch
git checkout -b feat/add-dark-mode-toggle
```

---

### 📝 Conventional Commit Messages

Write commit messages in the format: `type(optional-scope): short summary`.

| Type | When to use | Example |
|------|-------------|---------|
| `feat` | A new feature | `feat(api): add /health endpoint` |
| `fix` | A bug fix | `fix(auth): handle expired tokens correctly` |
| `docs` | Documentation only changes | `docs(contributing): add PR examples` |
| `refactor` | Code change that neither fixes a bug nor adds a feature | `refactor(parser): extract helper function` |
| `test` | Adding or updating tests | `test(debugging): cover empty input case` |
| `chore` | Build process, dependencies, tooling | `chore(deps): upgrade pytest to 8.2` |
| `style` | Formatting only, no logic change | `style: apply black and isort formatting` |

```bash
# Example commit
git commit -m "feat(debugging): add detection for mutable default arguments"
```

**Rules of thumb**
- Keep the summary under **72 characters**.
- Use the imperative mood: *"add"*, *"fix"*, *"update"* — not *"added"* or *"adds"*.
- Reference the issue in the body if relevant: `Closes #465`.

---

### 📨 Sample Pull Request Description

Use the template below when opening a PR. It mirrors the **Pull Request Checklist** above and helps reviewers understand the change quickly.

```markdown
## Summary
<!-- One or two sentences: what does this PR do and why? -->
Adds a `/health` endpoint that returns service status, used by Docker healthchecks and uptime monitors.

## Related Issue
Closes #123

## Changes
- Added `GET /health` route in `backend/app/routers/health.py`
- Registered the new router in `backend/app/main.py`
- Added unit test in `backend/tests/test_health.py`

## How to Test
1. Run `uvicorn app.main:app --reload`
2. Visit `http://localhost:8000/health`
3. Expected response: `{"status": "ok"}`

## Checklist
- [x] `pytest -v` passes (all tests green)
- [x] New feature has at least one test
- [x] Code has type hints and docstrings
- [x] README updated if behavior changed
- [x] Branch is up-to-date with `main`
- [x] PR description explains *what* and *why*

## Screenshots / Notes (optional)
<!-- Add screenshots, logs, or notes for the reviewer here. -->
```

---

### 🔁 End-to-End Example

Putting it all together for a hypothetical issue *#123 — Add /health endpoint*:

```bash
# 1. Create a branch
git checkout -b feat/123-add-health-endpoint

# 2. Make changes, then stage and commit
git add backend/app/routers/health.py backend/tests/test_health.py
git commit -m "feat(api): add /health endpoint for uptime checks"

# 3. Push the branch to your fork
git push -u origin feat/123-add-health-endpoint

# 4. Open a PR on GitHub using the description template above
```
## Getting Help

- Open an issue with the `question` label
- Join the project discussion channels and share updates in your pull request
- Tag `@imDarshanGK` in your issue or PR

---

## Code of Conduct

Be respectful, inclusive, and constructive. We're here to learn and build together.

---

Thank you for contributing! 🚀
---

## First-Time Contributors Guide

Never contributed to open source before? This section is for you!

### Step-by-Step for Beginners

**1. Find an issue**
- Go to Issues: https://github.com/imDarshanGK/AI-dev-assistant/issues
- Filter by good first issue or level:beginner label
- Comment /assign to get it assigned to you

**2. Set up upstream**

    git remote add upstream https://github.com/imDarshanGK/AI-dev-assistant.git
    git fetch upstream
    git merge upstream/main

**3. Always create a new branch**

    git checkout -b feat/your-feature-name

**4. Keep your fork synced**

    git fetch upstream
    git checkout main
    git merge upstream/main
    git push origin main

**5. Commit message format**

    feat: add new bug pattern for Python
    fix: correct typo in README
    docs: update contributing guide
    test: add edge case for empty input

**6. Before opening a PR**
- Run pytest -v and make sure all tests pass
- Make sure your branch is up to date with main
- Reference the issue in PR description: Closes #477

### Common Mistakes to Avoid
- Do not commit directly to main
- Do not open a PR without being assigned the issue
- Do not skip running tests before pushing
- Always sync with upstream before starting work
