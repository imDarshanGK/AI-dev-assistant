# AI Provider Service – Edge Cases

This document describes how the AI provider service handles common failure scenarios and unusual responses.

**Implementation:** `backend/app/services/ai_provider.py`  
**Tests:** `backend/tests/test_ai_provider.py`

## 1. LLM Disabled or API Key Missing

- If `LLM_ENABLED` is false, the provider does not make an API request.
- If `LLM_API_KEY` is empty or missing, the provider also skips the request.
- In both cases, `call_llm()` returns `None`.

## 2. Rate Limits (HTTP 429)

- HTTP 429 responses are treated as retryable errors.
- The service retries the request using exponential backoff.
- If all attempts fail, `call_llm()` returns `None`.

## 3. Server Errors (HTTP 5xx)

- HTTP 5xx responses are treated as retryable errors.
- The service waits between attempts using exponential backoff.
- If the retry limit is exhausted, the service returns `None`.

## 4. Client Errors (HTTP 4xx)

- Client errors other than HTTP 429 are not retried.
- The service logs the failure and returns `None`.
- For example, HTTP 401 indicates an authentication failure.

## 5. Request Timeout and Network Errors

- Timeout and connection-related errors are treated as retryable.
- The service retries according to the configured retry limit.
- If all attempts fail, it returns `None`.

## 6. Invalid or Unexpected API Responses

- Invalid JSON, missing response fields, or an unexpected response structure can cause parsing errors.
- These errors are caught by the general exception handler.
- The service logs the error and returns `None` without retrying.

## 7. Empty or Whitespace-Only Responses

- The service strips leading and trailing whitespace from the returned message.
- A whitespace-only response becomes an empty string (`""`).
- This is different from `None`, which indicates that the request failed or was skipped.

## 8. Retry Behaviour

- `LLM_MAX_RETRIES` controls the number of retries after the initial request.
- The maximum number of attempts is `LLM_MAX_RETRIES + 1`.
- The delay follows exponential backoff:

  `LLM_RETRY_BACKOFF * (2 ** attempt)`

- The service returns `None` after exhausting all retryable attempts.

## 9. Provider Name Detection

- The provider name is inferred from the configured base URL.
- Known URL patterns identify providers such as OpenAI, Groq, and Ollama.
- Unknown URLs are classified as `unknown`.
- Provider detection is used for logging and metrics; it does not change the request endpoint.

## 10. Configuration Behaviour

- Provider configuration values are loaded when the module is imported.
- Changing environment variables while the module is already loaded does not automatically update those values.
- Restarting the application or reloading the module is required for updated configuration to take effect.

## Summary

The AI provider service handles expected API failures gracefully by returning `None`, retrying temporary failures, and logging errors. One important distinction is that a successful API response containing only whitespace produces an empty string rather than `None`.