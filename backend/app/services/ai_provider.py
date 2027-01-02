"""
Optional LLM provider layer.
Set LLM_ENABLED=true + LLM_API_KEY in environment to enable.
Compatible with OpenAI, Groq, Together AI, Ollama.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Callable
from typing import TypedDict, TypeVar
from urllib.parse import urlparse

import httpx
from fastapi import HTTPException

from ..observability import (
    AI_PROVIDER_REQUEST_DURATION_SECONDS,
    AI_PROVIDER_REQUESTS_TOTAL,
    LLM_PROVIDER_RETRIES_TOTAL,
    metrics_enabled,
    observe_llm_provider_latency,
)

logger = logging.getLogger("ai_provider")

_NumberT = TypeVar("_NumberT", int, float)


def _parse_numeric(
    raw_value: object,
    parser: Callable[[str], _NumberT],
    default: _NumberT,
    *,
    minimum: _NumberT,
    strict_positive: bool = False,
) -> _NumberT:
    """Parse a bounded numeric value, guarding blanks, NaN, and type errors."""
    if raw_value is None:
        return default
    if isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            return default
        raw_input: object = text
    else:
        if isinstance(raw_value, bool):
            return default
        raw_input = raw_value
    try:
        value = parser(raw_input)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if value != value:  # NaN guard
        return default
    if strict_positive and value <= minimum:
        return default
    if not strict_positive and value < minimum:
        return default
    return value


def _safe_int_env(name: str, default: int, *, minimum: int = 0) -> int:
    return _parse_numeric(os.getenv(name), int, default, minimum=minimum)


def _safe_float_env(
    name: str, default: float, *, minimum: float = 0.0, strict_positive: bool = False
) -> float:
    return _parse_numeric(
        os.getenv(name),
        float,
        default,
        minimum=minimum,
        strict_positive=strict_positive,
    )


LLM_ENABLED = os.getenv("LLM_ENABLED", "false").lower() == "true"
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
_DEFAULT_LLM_TIMEOUT_SECONDS = 30.0


def _parse_timeout_seconds(
    raw_value: object, default: float = _DEFAULT_LLM_TIMEOUT_SECONDS
) -> float:
    return _parse_numeric(
        raw_value,
        float,
        default,
        minimum=0.0,
        strict_positive=True,
    )


LLM_TIMEOUT = _parse_timeout_seconds(
    os.getenv("LLM_TIMEOUT_SECONDS"), _DEFAULT_LLM_TIMEOUT_SECONDS
)
LLM_MAX_RETRIES = _safe_int_env("LLM_MAX_RETRIES", 3, minimum=0)
LLM_RETRY_BACKOFF = _safe_float_env("LLM_RETRY_BACKOFF", 1.0, minimum=0.0)


class LLMProviderResponse(TypedDict, total=False):
    """Consistent, sanitized response shape returned by structured provider calls."""

    success: bool
    content: str | None
    error: str | None
    provider: str
    failure_type: str | None
    retryable: bool
    retry_suggestion: str | None
    fallback_available: bool


_FAILURE_MESSAGES: dict[str, tuple[str, bool, str]] = {
    "disabled": (
        "LLM provider is disabled or missing credentials.",
        False,
        "Enable LLM_ENABLED and configure LLM_API_KEY, or use fallback.",
    ),
    "configuration_error": (
        "LLM provider configuration is invalid.",
        False,
        "Verify LLM_BASE_URL and provider settings.",
    ),
    "timeout": (
        "LLM provider request timed out.",
        True,
        "Retry in a few seconds or switch to fallback.",
    ),
    "connection_error": (
        "Unable to reach LLM provider.",
        True,
        "Check network connectivity or retry shortly.",
    ),
    "rate_limited": (
        "LLM provider rate limit exceeded.",
        True,
        "Retry after backoff or switch providers.",
    ),
    "provider_error": (
        "LLM provider returned a server error.",
        True,
        "Retry in a few seconds or switch providers.",
    ),
    "client_error": (
        "LLM provider rejected the request.",
        False,
        "Check API key and request format. Fallback available.",
    ),
    "invalid_response": (
        "LLM provider returned an unreadable response.",
        False,
        "Fallback response used due to invalid provider payload.",
    ),
    "unexpected_error": (
        "LLM provider encountered an unexpected failure.",
        False,
        "Fallback response used due to internal provider failure.",
    ),
}


def _map_failure_response(
    provider_name: str,
    failure_type: str,
    *,
    error_override: str | None = None,
) -> LLMProviderResponse:
    """Map an internal failure classification to a safe, consistent response shape."""
    default_msg, retryable, suggestion = _FAILURE_MESSAGES.get(
        failure_type, _FAILURE_MESSAGES["unexpected_error"]
    )
    return {
        "success": False,
        "content": None,
        "error": error_override or default_msg,
        "provider": provider_name,
        "failure_type": failure_type,
        "retryable": retryable,
        "retry_suggestion": suggestion,
        "fallback_available": True,
    }


def _validate_base_url(base_url: str) -> str | None:
    """Return normalized base URL or None if malformed."""
    candidate = (base_url or "").strip().rstrip("/")
    if not candidate:
        return None
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return candidate


def _get_provider_name(base_url: str) -> str:
    parsed = urlparse(base_url or "")
    hostname = parsed.hostname or ""
    if "openai" in hostname:
        return "openai"
    elif "groq" in hostname:
        return "groq"
    elif "together" in hostname:
        return "together"
    elif "localhost" in hostname or "127.0.0.1" in hostname:
        return "ollama"
    return "unknown"


def _build_request_headers() -> dict[str, str]:
    """Build authorization and content-type headers for chat completions."""
    return {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }


def _build_chat_payload(system: str, user: str) -> dict[str, object]:
    """Build the OpenAI-compatible chat completions request payload."""
    return {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.2,
        "max_tokens": 1024,
    }


def _build_log_extra(
    provider_name: str,
    attempt: int,
    start_time: float,
    **fields: object,
) -> dict[str, object]:
    """Build structured log metadata with elapsed latency for an LLM attempt."""
    return {
        "provider": provider_name,
        "attempt": attempt + 1,
        "latency_ms": int((time.time() - start_time) * 1000),
        **fields,
    }


def _record_retry_metric(provider_name: str, failure_type: str) -> None:
    """Increment the provider retry metric when metrics are enabled."""
    if metrics_enabled():
        LLM_PROVIDER_RETRIES_TOTAL.labels(
            provider=provider_name, failure_type=failure_type
        ).inc()


def _record_request_metrics(
    provider_name: str,
    status: str,
    duration_seconds: float | None = None,
) -> None:
    """Record AI provider request count and optional latency when metrics are enabled."""
    if not metrics_enabled():
        return
    AI_PROVIDER_REQUESTS_TOTAL.labels(provider=provider_name, status=status).inc()
    if duration_seconds is not None:
        AI_PROVIDER_REQUEST_DURATION_SECONDS.labels(provider=provider_name).observe(
            duration_seconds
        )


def _extract_completion_text(data: object) -> str | None:
    """Safely extract and normalize assistant text without raising on bad shapes."""
    if not isinstance(data, dict):
        return None
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    message = first.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    if not isinstance(content, str):
        return None
    return content.strip()


def _validate_prompts(system: object, user: object) -> None:
    """Reject missing, non-string, or blank system/user prompts with HTTP 422."""
    for name, value in (("system", system), ("user", user)):
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(
                status_code=422,
                detail=f"{name} must be a non-empty string",
            )


def _log_and_map_failure(
    provider_name: str,
    failure_type: str,
    message: str,
    *,
    attempt: int | None = None,
    start_time: float | None = None,
    request_start: float | None = None,
    record_metrics: bool = True,
    **extra_fields: object,
) -> LLMProviderResponse:
    """Log an LLM terminal failure, record metrics, and return the sanitized payload."""
    if attempt is not None and start_time is not None:
        extra = _build_log_extra(
            provider_name,
            attempt,
            start_time,
            failure_type=failure_type,
            **extra_fields,
        )
    else:
        extra = {
            "provider": provider_name,
            "failure_type": failure_type,
            **extra_fields,
        }
    logger.error(message, extra=extra)
    if record_metrics:
        duration_seconds = (
            time.perf_counter() - request_start if request_start is not None else None
        )
        _record_request_metrics(provider_name, failure_type, duration_seconds)
    return _map_failure_response(provider_name, failure_type)


async def call_llm_detailed(
    system: str,
    user: str,
    *,
    timeout_seconds: float | None = None,
) -> LLMProviderResponse:
    """Execute an LLM request and return a sanitized, consistent response shape."""
    _validate_prompts(system, user)

    provider_name = _get_provider_name(LLM_BASE_URL)
    if not is_enabled():
        _record_request_metrics(provider_name, "disabled")
        return _map_failure_response(provider_name, "disabled")

    normalized_url = _validate_base_url(LLM_BASE_URL)
    if normalized_url is None:
        return _log_and_map_failure(
            provider_name,
            "configuration_error",
            "LLM provider configuration error: invalid base URL",
            retry_suggestion=_FAILURE_MESSAGES["configuration_error"][2],
        )

    effective_timeout = (
        _parse_timeout_seconds(timeout_seconds, LLM_TIMEOUT)
        if timeout_seconds is not None
        else _parse_timeout_seconds(LLM_TIMEOUT, _DEFAULT_LLM_TIMEOUT_SECONDS)
    )
    headers = _build_request_headers()
    payload = _build_chat_payload(system, user)
    request_start = time.perf_counter()
    max_retries = max(0, int(LLM_MAX_RETRIES))
    last_failure_type = "unexpected_error"

    for attempt in range(max_retries + 1):
        start_time = time.time()
        failure_type = "unexpected_error"
        try:
            async with httpx.AsyncClient(timeout=effective_timeout) as client:
                with observe_llm_provider_latency(provider_name):
                    try:
                        r = await asyncio.wait_for(
                            client.post(
                                f"{normalized_url}/chat/completions",
                                headers=headers,
                                json=payload,
                            ),
                            timeout=effective_timeout,
                        )
                    except asyncio.TimeoutError as exc:
                        raise httpx.TimeoutException("LLM request timed out") from exc
                r.raise_for_status()
                data = r.json()

            content = _extract_completion_text(data)
            if content is None:
                return _log_and_map_failure(
                    provider_name,
                    "invalid_response",
                    "LLM provider returned malformed payload",
                    attempt=attempt,
                    start_time=start_time,
                    request_start=request_start,
                )

            logger.info(
                "LLM request successful",
                extra=_build_log_extra(provider_name, attempt, start_time),
            )
            _record_request_metrics(
                provider_name,
                "success",
                time.perf_counter() - request_start,
            )
            return {
                "success": True,
                "content": content,
                "error": None,
                "provider": provider_name,
                "failure_type": None,
                "retryable": False,
                "retry_suggestion": None,
                "fallback_available": True,
            }

        except httpx.HTTPStatusError as e:
            status_code = e.response.status_code
            if status_code == 429 or status_code >= 500:
                failure_type = "http_error"
                last_failure_type = (
                    "rate_limited" if status_code == 429 else "provider_error"
                )
                logger.warning(
                    f"LLM provider error ({status_code})",
                    extra=_build_log_extra(
                        provider_name,
                        attempt,
                        start_time,
                        status_code=status_code,
                        failure_type=failure_type,
                    ),
                )
            else:
                return _log_and_map_failure(
                    provider_name,
                    "client_error",
                    f"LLM client error ({status_code})",
                    attempt=attempt,
                    start_time=start_time,
                    request_start=request_start,
                    status_code=status_code,
                    retry_suggestion="Check API key and request format. Fallback available.",
                )

        except (httpx.InvalidURL, httpx.UnsupportedProtocol) as e:
            return _log_and_map_failure(
                provider_name,
                "configuration_error",
                f"LLM provider configuration error: {e.__class__.__name__}",
                attempt=attempt,
                start_time=start_time,
                request_start=request_start,
            )

        except httpx.RequestError as e:
            failure_type = (
                "timeout"
                if isinstance(e, httpx.TimeoutException)
                else "connection_error"
            )
            last_failure_type = failure_type
            logger.warning(
                f"LLM request failed: {e.__class__.__name__}",
                extra=_build_log_extra(
                    provider_name,
                    attempt,
                    start_time,
                    failure_type=failure_type,
                ),
            )

        except (json.JSONDecodeError, ValueError) as e:
            return _log_and_map_failure(
                provider_name,
                "invalid_response",
                f"LLM response parse error: {e.__class__.__name__}",
                attempt=attempt,
                start_time=start_time,
                request_start=request_start,
            )

        except Exception as e:
            return _log_and_map_failure(
                provider_name,
                "unexpected_error",
                f"LLM unexpected error: {e.__class__.__name__}",
                attempt=attempt,
                start_time=start_time,
                request_start=request_start,
            )

        if attempt < max_retries:
            _record_retry_metric(provider_name, failure_type)
            sleep_time = max(0.0, LLM_RETRY_BACKOFF) * (2**attempt)
            await asyncio.sleep(sleep_time)

    final_msg = f"Provider failure ({last_failure_type}) after {max_retries} retries."
    logger.error(
        final_msg,
        extra={
            "success": False,
            "error": final_msg,
            "provider": provider_name,
            "failure_type": "retries_exhausted",
            "last_failure_type": last_failure_type,
            "retry_suggestion": "Please retry in a few seconds or switch providers.",
            "fallback_available": True,
        },
    )
    _record_request_metrics(
        provider_name,
        "retries_exhausted",
        time.perf_counter() - request_start,
    )
    return _map_failure_response(
        provider_name,
        last_failure_type,
        error_override=final_msg,
    )


async def call_llm(
    system: str,
    user: str,
    *,
    timeout_seconds: float | None = None,
) -> str | None:
    """Return LLM text response or None if disabled/error."""
    result = await call_llm_detailed(system, user, timeout_seconds=timeout_seconds)
    return result["content"] if result["success"] else None


def is_enabled() -> bool:
    return LLM_ENABLED and bool(LLM_API_KEY and LLM_API_KEY.strip())
