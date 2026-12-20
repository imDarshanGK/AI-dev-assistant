"""
Optional LLM provider layer.
Set LLM_ENABLED=true + LLM_API_KEY in environment to enable.
Compatible with OpenAI, Groq, Together AI, Ollama.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from urllib.parse import urlparse

import httpx

from ..observability import (
    AI_PROVIDER_REQUEST_DURATION_SECONDS,
    AI_PROVIDER_REQUESTS_TOTAL,
    LLM_PROVIDER_RETRIES_TOTAL,
    metrics_enabled,
)

logger = logging.getLogger("ai_provider")

LLM_ENABLED = os.getenv("LLM_ENABLED", "false").lower() == "true"
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
LLM_RETRY_BACKOFF = float(os.getenv("LLM_RETRY_BACKOFF", "1.0"))


def _get_provider_name(base_url: str) -> str:
    parsed = urlparse(base_url)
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


async def call_llm(system: str, user: str) -> str | None:
    """Return LLM text response or None if disabled/error."""
    provider_name = _get_provider_name(LLM_BASE_URL)
    if not is_enabled():
        _record_request_metrics(provider_name, "disabled")
        return None

    headers = _build_request_headers()
    payload = _build_chat_payload(system, user)
    request_start = time.perf_counter()

    for attempt in range(LLM_MAX_RETRIES + 1):
        start_time = time.time()
        failure_type = "unexpected_error"
        try:
            async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
                r = await client.post(
                    f"{LLM_BASE_URL}/chat/completions",
                    headers=headers,
                    json=payload,
                )
                r.raise_for_status()
                data = r.json()
                logger.info(
                    "LLM request successful",
                    extra=_build_log_extra(provider_name, attempt, start_time),
                )
                content = data["choices"][0]["message"]["content"].strip()
                _record_request_metrics(
                    provider_name,
                    "success",
                    time.perf_counter() - request_start,
                )
                return content

        except httpx.HTTPStatusError as e:
            status_code = e.response.status_code
            if status_code == 429 or status_code >= 500:
                failure_type = "http_error"
                logger.warning(
                    f"LLM provider error ({status_code})",
                    extra=_build_log_extra(
                        provider_name,
                        attempt,
                        start_time,
                        failure_type=failure_type,
                    ),
                )
            else:
                # 4xx error (not 429), don't retry
                logger.error(
                    f"LLM client error ({status_code})",
                    extra=_build_log_extra(
                        provider_name,
                        attempt,
                        start_time,
                        failure_type="client_error",
                        retry_suggestion="Check API key and request format. Fallback available.",
                    ),
                )
                _record_request_metrics(
                    provider_name,
                    "client_error",
                    time.perf_counter() - request_start,
                )
                return None

        except httpx.RequestError as e:
            failure_type = (
                "timeout"
                if isinstance(e, httpx.TimeoutException)
                else "connection_error"
            )
            logger.warning(
                f"LLM request failed: {e.__class__.__name__}",
                extra=_build_log_extra(
                    provider_name,
                    attempt,
                    start_time,
                    failure_type=failure_type,
                ),
            )
        except Exception as e:
            logger.error(
                f"LLM unexpected error: {e}",
                extra=_build_log_extra(
                    provider_name,
                    attempt,
                    start_time,
                    failure_type="unexpected_error",
                ),
            )
            _record_request_metrics(
                provider_name,
                "unexpected_error",
                time.perf_counter() - request_start,
            )
            return None

        if attempt < LLM_MAX_RETRIES:
            _record_retry_metric(provider_name, failure_type)
            sleep_time = LLM_RETRY_BACKOFF * (2**attempt)
            await asyncio.sleep(sleep_time)

    logger.error(
        f"Provider timeout after {LLM_MAX_RETRIES} retries.",
        extra={
            "success": False,
            "error": f"Provider timeout after {LLM_MAX_RETRIES} retries.",
            "provider": provider_name,
            "failure_type": "retries_exhausted",
            "retry_suggestion": "Please retry in a few seconds or switch providers.",
            "fallback_available": True,
        },
    )
    _record_request_metrics(
        provider_name,
        "retries_exhausted",
        time.perf_counter() - request_start,
    )
    return None


def is_enabled() -> bool:
    return LLM_ENABLED and bool(LLM_API_KEY)
