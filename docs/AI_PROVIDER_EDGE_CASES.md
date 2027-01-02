# AI Provider Service — Edge Cases & Caveats

Reference for the optional LLM provider layer: what `call_llm()` sends, what it returns, when it retries, and the configuration traps that are easy to miss. Intended for contributors wiring this service into a feature or debugging why it silently returns `None`.

**Source:** [`backend/app/services/ai_provider.py`](../backend/app/services/ai_provider.py)
**Tests:** [`backend/tests/test_ai_provider.py`](../backend/tests/test_ai_provider.py)
**Related config:** [`backend/app/config.py`](../backend/app/config.py) (`Settings.llm_*` — see the divergence warning below)

> This is **not** the service behind `/analyze/` or `/chat`. Those use `LLMAnalysisClient` in `backend/app/services/llm_analysis.py`, documented in [`LLM_ANALYSIS_EDGE_CASES.md`](LLM_ANALYSIS_EDGE_CASES.md). The two modules read the same `LLM_*` environment variables but parse them differently and fail differently (`llm_analysis` raises `LLMAnalysisError`; this module returns `None`). At the time of writing, `call_llm()` has no production caller in the repo — only its tests import it — so there is no route-level behaviour (status codes, fallback text) to document here; the contract below is the whole surface.

---

## Contract at a glance

| Function | Returns | Raises |
|---|---|---|
| `is_enabled()` | `True` only if `LLM_ENABLED` parsed true **and** `LLM_API_KEY` is non-blank | — |
| `call_llm(system, user)` | Stripped response text (`str`), `""` for a whitespace-only reply, or `None` on disabled/error | `HTTPException(422)` for a blank/non-string `system` or `user`; provider, network, and malformed-response errors are **not** raised — they all become `None` |
| `call_llm_detailed(system, user)` | Structured dict: `success`, `content`, `error`, `provider`, `failure_type`, `retryable`, `retry_suggestion`, `fallback_available` | Same `422` input check as `call_llm()` |

- **`None` from `call_llm()` is overloaded.** Disabled, missing key, invalid base URL, `401`, exhausted `429`/`5xx` retries, timeout, connection failure, and a malformed provider response are indistinguishable to the caller. Use `call_llm_detailed()` when the distinction matters: its `failure_type` is one of `disabled`, `configuration_error`, `timeout`, `connection_error`, `rate_limited`, `provider_error`, `client_error`, `invalid_response`, or `unexpected_error`, with a `retryable` flag and a human-readable `error`/`retry_suggestion`. Note the exhausted-retries error text is `Provider failure (<last failure_type>) after N retries.` while `failure_type` itself stays the last failure's type.
- **`""` is not `None`.** A successful response whose content is only whitespace returns the empty string after `.strip()`. Code written as `if result:` treats both the same; code written as `if result is None:` does not. Internal whitespace and newlines are preserved — only the ends are stripped.
- **Cancellation still propagates.** `asyncio.CancelledError` is not caught, so cancelling the awaiting task (including during the retry backoff sleep) aborts the call instead of returning `None`.

---

## Configuration

All values are read from the environment **once, at import time**, into module constants. Changing an environment variable after the process starts has no effect until restart (the tests reload the module to change them). This module does **not** read `Settings` from `config.py`, and the two parsers disagree:

| Variable | Default | Parsing in `ai_provider.py` | Trap |
|---|---|---|---|
| `LLM_ENABLED` | `"false"` | Only the exact string `true` (case-insensitive) enables | `"1"`, `"yes"`, `"on"`, and `" true "` (with spaces) all leave this module disabled, even though `config.py`'s `_bool_env` accepts them for `settings.llm_enabled` |
| `LLM_API_KEY` | `""` | Any non-blank string | A whitespace-only key counts as missing and disables the service, even for a local Ollama that needs no real key — set a dummy value (the tests use `"ollama"`) |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | Trimmed, trailing slashes stripped, scheme/host validated per call | See URL rules below |
| `LLM_MODEL` | `gpt-4o-mini` | Sent verbatim in every payload | No validation; a model the provider doesn't serve surfaces only as a `4xx` → `None` |
| `LLM_TIMEOUT_SECONDS` | `30` | Safe float parse, truncated to `int` | Non-numeric, blank, `NaN`, zero, or negative values fall back to `30` — no import-time crash. Fractional values truncate (`30.9` → `30`) |
| `LLM_MAX_RETRIES` | `3` | Safe int parse | Non-numeric, blank, or negative values fall back to `3`; `0` means exactly one attempt |
| `LLM_RETRY_BACKOFF` | `1.0` | Safe float parse | Non-numeric, blank, `NaN`, or negative values fall back to `1.0`; `0` retries immediately |

- **Invalid numeric values never crash import.** They fall back to the defaults above. `LLM_MAX_RETRIES=0` means exactly one attempt.
- **Enablement is checked once**, before the first attempt. Nothing re-reads the environment mid-call.

### Base URL rules

- The base URL is trimmed and trailing slashes are stripped before `/chat/completions` is appended, so `https://api.openai.com/v1/` and `https://api.openai.com/v1` behave the same. A base URL that is blank, missing a scheme, or missing a host (e.g. `api.openai.com/v1`, `ftp://host/v1`) is a `configuration_error`: no request is sent and `call_llm()` returns `None`.
- The `/v1`-style path prefix is the operator's responsibility. Pointing `LLM_BASE_URL` at a bare host posts to `<host>/chat/completions`, which most providers will `404` (a non-retryable `4xx` → `None`).
- **Provider name is only a label.** `_get_provider_name()` substring-matches the hostname (`openai`, `groq`, `together`, `localhost`/`127.0.0.1` → `ollama`, otherwise `unknown`) for logs and metric labels. It does not change the request in any way, and substring matching can mislabel: a hostname merely *containing* `openai` (e.g. `notopenai.example.com`) is labelled `openai`. A self-hosted OpenAI-compatible server on a LAN hostname is labelled `unknown` but works the same.

---

## Request shape

Every attempt sends the identical payload, built once before the retry loop:

```json
{
  "model": "<LLM_MODEL>",
  "messages": [
    { "role": "system", "content": "<system argument>" },
    { "role": "user", "content": "<user argument>" }
  ],
  "temperature": 0.2,
  "max_tokens": 1024
}
```

- **Fixed parameters.** `temperature` (0.2) and `max_tokens` (1024) are hardcoded; there is no per-call override, no streaming, no tools/functions, and no conversation history — exactly one system and one user message per call. Responses longer than the token cap come back truncated by the provider, and the module does not check `finish_reason`, so truncation is invisible to the caller.
- **Blank input is rejected, oversized input is not truncated.** A non-string or whitespace-only `system`/`user` raises `HTTPException(422)` (`<field> must be a non-empty string`) before the enabled check — so even a disabled provider raises on blank input instead of returning `None`. There is no length limit here; oversized prompts are the provider's problem (typically a `400`/`413` → immediate `None`). Any length limiting (e.g. `MAX_CODE_CHARS`) must happen in the caller.
- **Auth header is always sent**: `Authorization: Bearer <LLM_API_KEY>`, including to local Ollama endpoints. There is no way to omit it or add provider-specific headers.

---

## Response handling

On a `2xx`, the module reads exactly one path: `data["choices"][0]["message"]["content"]`, strips it, and returns it.

- Additional choices, `usage`, `finish_reason`, and any provider-specific fields are ignored.
- **Malformed success responses return `None` immediately, with no retry**: invalid JSON, a non-object body, a missing `choices` key, `choices: []`, or a `content` that is `null`/not a string all become `failure_type: invalid_response` in `call_llm_detailed()`. A provider that intermittently returns a broken `200` body will not be retried, unlike one that returns `500`.
- Unexpected exceptions are also swallowed as `failure_type: unexpected_error`, logging `LLM unexpected error: ...` — check the logs before assuming the provider is at fault.

---

## Retry and failure behaviour

Attempts = `LLM_MAX_RETRIES + 1` (4 by default). A fresh `httpx.AsyncClient` is created per attempt, and `LLM_TIMEOUT_SECONDS` applies **per attempt**, not to the whole call.

| Failure | Retried? | After final attempt |
|---|---|---|
| `429` or `5xx` | Yes | `None` |
| Timeout / connection error (`httpx.RequestError`) | Yes | `None` |
| Other `4xx` (`400`, `401`, `403`, `404`, …) | **No — returns `None` on first response** | — |
| Malformed `2xx` body / unexpected exception | **No — returns `None` immediately** | — |
| Disabled or no API key | No request is made at all | `None` |

- **Backoff** between attempts is `LLM_RETRY_BACKOFF * 2**attempt` — 1s, 2s, 4s with defaults. There is no jitter and the provider's `Retry-After` header is ignored, so a `429` is retried on the module's own schedule regardless of what the provider asked for.
- **Worst-case latency compounds**: with defaults, a provider that hangs until timeout on every attempt takes up to `4 × 30s + (1+2+4)s = 127s` before returning `None`. There is no overall deadline; callers with a request budget must wrap the call in their own timeout.
- **Exhausted retries name the last failure**: the final error is `Provider failure (<last failure_type>) after N retries.` (e.g. `rate_limited`, `provider_error`, `timeout`, `connection_error`).
- **Retry metric**: when metrics are enabled, `LLM_PROVIDER_RETRIES_TOTAL` is incremented once per retry actually scheduled, labelled by `provider` and `failure_type` (`http_error`, `timeout`, or `connection_error`). The final failed attempt, non-retryable `4xx`s, and malformed responses do not increment it, so the counter measures retries, not failures.
- Per-attempt logs include `provider`, 1-based `attempt`, and `latency_ms`. The API key and prompt/response content are not logged.

---

## Examples

Configuration (Groq-style endpoint; note the dummy-key rule for Ollama above):

```bash
LLM_ENABLED=true
LLM_API_KEY=<provider key>
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=llama3-8b-8192
```

Direct calls:

```python
from app.services.ai_provider import call_llm, is_enabled

if not is_enabled():
    ...  # not configured: LLM_ENABLED is not exactly "true", or no key

result = await call_llm("You are a code reviewer.", "Review: def f(): pass")
# "Looks fine."        -> provider text, stripped
# ""                   -> provider replied with whitespace only
# None                 -> disabled, 4xx, malformed body, or retries exhausted
#                         (check the ai_provider logs to tell which)
```

| Situation | Result |
|---|---|
| `LLM_ENABLED=1` with a valid key | `None`, no request sent (only `"true"` enables this module) |
| `LLM_ENABLED=true`, `LLM_API_KEY` unset, local Ollama running | `None`, no request sent (set a dummy key) |
| `LLM_BASE_URL=https://api.openai.com/v1/` (trailing slash) | Normalized; posts to `.../v1/chat/completions` |
| `LLM_BASE_URL=api.openai.com/v1` (no scheme) | `None`, no request sent (`configuration_error`) |
| `call_llm("", "hi")` | Raises `HTTPException(422)`, even when disabled |
| Provider returns `401` (bad key) | `None` after 1 attempt, no retry |
| Provider returns `429`, then `200` | Text returned; 1 retry counted in the metric |
| Provider returns `200` with `{"choices": []}` | `None` after 1 attempt, no retry |
| Provider hangs on every attempt (defaults) | `None` after ~127s |
| `LLM_TIMEOUT_SECONDS=abc` | Falls back to the 30s default; no crash |
