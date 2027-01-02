# Chat Router Edge Cases

## Overview

The chat router provides two endpoints for interacting
with the AI coding assistant. Both support live LLM
responses and a rule-based fallback.

## 1. Available Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/chat` | Simple chat response |
| POST | `/chat/message` | Extended chat with provider metadata |

### Important Differences

- `/chat` uses intermediate level for live LLM responses
  and beginner level for fallback responses.
- `/chat/message` passes the requested level to both paths.
- `/chat` returns only the response text.
- `/chat/message` returns provider, model, mode, and reply.
- Both endpoints attempt fallback when the LLM raises an exception.
- A successful fallback can return HTTP 200 even if the LLM fails.

## 2. Request Constraints

| Field | Type | Required | Constraints |
| --- | --- | --- | --- |
| `message` | string | Yes | 1-4,000 characters before sanitization |
| `code` | string or null | No | Maximum 20,000 characters by default |
| `history` | array of strings | No | Maximum 20 entries; defaults to `[]` |
| `level` | string | No | `/chat/message` only; defaults to `beginner` |

### Validation Edge Cases

- Missing or empty messages return HTTP 422.
- Messages exceeding 4,000 characters return HTTP 422.
- Code exceeding `MAX_CODE_CHARS` returns HTTP 422.
- Code can be omitted or explicitly set to `null`.
- History containing more than 20 entries returns HTTP 422.
- Alternating user and assistant history entries are not enforced.
- Supported LLM levels are `beginner`, `intermediate`, and `advanced`.
- Unsupported level strings may pass schema validation but fail
  LLM validation, triggering fallback.

### Example Request

POST /chat/message

```json
{
  "message": "Why does my function crash?",
  "code": "def divide(a, b):\n    return a / b",
  "history": [],
  "level": "beginner"
}
```


## 3. Response Formats

### POST /chat

Both live LLM and fallback responses use the same structure:

```json
{
  "response": "The assistant's reply."
}
```

The response does not include provider, model, or mode metadata.
Clients cannot reliably determine whether fallback occurred.

### POST /chat/message

Example successful live LLM response:

```json
{
  "provider": "openai-compatible",
  "model": "gpt-4o-mini",
  "mode": "live-llm",
  "reply": "The assistant's reply."
}
```

Example fallback response with default configuration:

```json
{
  "provider": "rule-based",
  "model": "local-rule-engine-v1",
  "mode": "ready+chat_fallback",
  "reply": "The fallback assistant's reply."
}
```

### Response Edge Cases

- HTTP 200 does not guarantee that the live LLM succeeded.
- Clients using `/chat/message` should inspect the `mode` field
  to distinguish live responses from fallback responses.
- Provider and model values depend on the application configuration.
- Exceptions raised by the fallback function are not caught
  by the chat router.


## 4. Configuration Constraints

| Environment Variable | Default | Purpose |
| --- | --- | --- |
| LLM_ENABLED | False | Enables live LLM integration |
| LLM_API_KEY | Unset | API key required for live LLM |
| LLM_BASE_URL | https://api.openai.com/v1 | LLM API base URL |
| LLM_MODEL | gpt-4o-mini | Live LLM model |
| LLM_TIMEOUT_SECONDS | 30 | HTTP client timeout |
| LLM_MAX_RETRIES | 3 | Maximum retry count |
| LLM_RETRY_BACKOFF | 1.0 | Retry backoff setting |
| MAX_CODE_CHARS | 20000 | Request code character limit |
| AI_PROVIDER | rule-based | Fallback provider metadata |
| AI_MODEL | local-rule-engine-v1 | Fallback model metadata |

### Configuration Edge Cases

- Live LLM requires both LLM_ENABLED and a non-blank API key.
- Enabling the LLM without an API key results in fallback.
- The LLM base URL must use HTTP or HTTPS and contain a host.
- Invalid or non-positive integer settings revert to their defaults.
- Setting LLM_MAX_RETRIES to zero does not disable retries;
  it restores the default retry count.
- LLM_TIMEOUT_SECONDS is not an overall endpoint deadline.
  Retries and backoff may increase total response time.
- API keys must not be committed to the repository.


## 5. Failure Modes and Fallback Behavior

| Scenario | Expected Behavior |
| --- | --- |
| LLM disabled | Rule-based fallback |
| Missing or blank API key | Rule-based fallback |
| Invalid LLM base URL | Fallback after configuration error |
| LLM request timeout | Fallback if the LLM ultimately fails |
| Provider API error | Fallback if the LLM ultimately fails |
| Unsupported explanation level | Fallback if rejected by the LLM |
| Invalid request schema | HTTP 422 before router execution |
| Fallback raises an exception | Exception propagates |

### Fallback Limitations

- Without code context, the fallback provides a generic
  availability message and may echo the user's question.
- With code context, the fallback uses rule-based analysis
  rather than live AI-generated reasoning.
- The fallback considers only the last three history entries
  when code context is available.
- The router catches LLM exceptions without exposing their
  details in the response.
- Clients should not assume that a successful HTTP response
  indicates successful communication with the LLM provider.


## 6. Additional Edge Cases

### Conversation History

- The request schema accepts up to 20 history entries.
- The live LLM uses only the most recent eight entries.
- Each retained LLM history entry is limited to 4,000
  characters after sanitization.
- An oversized retained history entry triggers LLM validation
  failure and fallback.
- The rule-based fallback uses only the last three entries
  when code context is available.

### Sanitization and Whitespace

- Code sanitization removes null bytes and ANSI escape sequences.
- Text sanitization additionally removes certain control characters.
- Common whitespace is preserved during text sanitization.
- Whitespace-only messages can pass request schema validation
  but are rejected by the live LLM validator, triggering fallback.
- LLM explanation levels are normalized by trimming whitespace
  and converting to lowercase.
- The fallback receives the schema-sanitized level rather than
  the normalized LLM level.


### Rate Limiting and Middleware

- The rate-limiting middleware in main.py applies to
  explanation, debugging, suggestions, and analysis endpoints.
- Neither /chat nor /chat/message is included in that
  middleware's rate-limit enforcement.
- Chat responses still receive rate-limit headers.
  These headers do not indicate that chat requests are
  being counted by this middleware.
- Chat responses also receive processing-time and API
  version headers.
- Deployments may enforce additional limits externally.

## 7. Contributor Checklist

- Test both chat endpoints.
- Verify behavior with and without code context.
- Check message and history length boundaries.
- Test supported and unsupported explanation levels.
- Verify behavior when the LLM is disabled or unavailable.
- Inspect the mode field when using /chat/message.
- Never expose API keys in examples or logs.
- Do not assume that HTTP 200 indicates live LLM success.
