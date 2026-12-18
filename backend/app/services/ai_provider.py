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

from ..observability import LLM_PROVIDER_RETRIES_TOTAL, metrics_enabled

logger = logging.getLogger("ai_provider")

LLM_ENABLED = os.getenv("LLM_ENABLED", "false").lower() == "true"
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o-mini")
LLM_TIMEOUT = int(os.getenv("LLM_TIMEOUT_SECONDS", "30"))
LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "3"))
LLM_RETRY_BACKOFF = float(os.getenv("LLM_RETRY_BACKOFF", "1.0"))


def _get_provider_name(base_url: str) -> str:
    """Identify the LLM provider from its base URL."""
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


def _extract_response_content(data: object) -> str:
    """Validate an OpenAI-compatible response and extract its text content."""
    if not isinstance(data, dict):
        raise TypeError("Provider response must be a JSON object")

    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("Provider response contains no choices")

    first_choice = choices[0]
    if not isinstance(first_choice, dict):
        raise TypeError("Provider response choice must be an object")

    message = first_choice.get("message")
    if not isinstance(message, dict):
        raise TypeError("Provider response message must be an object")

    content = message.get("content")
    if not isinstance(content, str):
        raise TypeError("Provider response content must be a string")

    return content.strip()


async def call_llm(system: str, user: str) -> str | None:
    """Return LLM text response or None if disabled or an error occurs."""
    if not LLM_ENABLED or not LLM_API_KEY:
        return None

    provider_name = _get_provider_name(LLM_BASE_URL)
    headers = {
        "Authorization": f"Bearer {LLM_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": LLM_MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.2,
        "max_tokens": 1024,
    }

    last_failure_type = "unexpected_error"

    for attempt in range(LLM_MAX_RETRIES + 1):
        start_time = time.time()
        failure_type = "unexpected_error"

        try:
            async with httpx.AsyncClient(timeout=LLM_TIMEOUT) as client:
                response = await client.post(
                    f"{LLM_BASE_URL}/chat/completions",
                    headers=headers,
                    json=payload,
                )
                response.raise_for_status()

                try:
                    data = response.json()
                    content = _extract_response_content(data)
                except (ValueError, TypeError) as exc:
                    latency_ms = int((time.time() - start_time) * 1000)
                    logger.error(
                        "Invalid response from LLM provider",
                        extra={
                            "provider": provider_name,
                            "attempt": attempt + 1,
                            "latency_ms": latency_ms,
                            "failure_type": "invalid_response",
                            "error": str(exc),
                        },
                    )
                    return None

                latency_ms = int((time.time() - start_time) * 1000)
                logger.info(
                    "LLM request successful",
                    extra={
                        "provider": provider_name,
                        "attempt": attempt + 1,
                        "latency_ms": latency_ms,
                    },
                )
                return content

        except httpx.HTTPStatusError as exc:
            latency_ms = int((time.time() - start_time) * 1000)
            status_code = exc.response.status_code

            if status_code == 429 or status_code >= 500:
                failure_type = "http_error"
                logger.warning(
                    "LLM provider returned a retryable HTTP error",
                    extra={
                        "provider": provider_name,
                        "attempt": attempt + 1,
                        "latency_ms": latency_ms,
                        "status_code": status_code,
                        "failure_type": failure_type,
                    },
                )
            else:
                logger.error(
                    "LLM provider returned a non-retryable HTTP error",
                    extra={
                        "provider": provider_name,
                        "attempt": attempt + 1,
                        "latency_ms": latency_ms,
                        "status_code": status_code,
                        "failure_type": "client_error",
                        "retry_suggestion": (
                            "Check API key and request format. Fallback available."
                        ),
                    },
                )
                return None

        except httpx.RequestError as exc:
            latency_ms = int((time.time() - start_time) * 1000)
            failure_type = (
                "timeout"
                if isinstance(exc, httpx.TimeoutException)
                else "connection_error"
            )
            logger.warning(
                "LLM request failed",
                extra={
                    "provider": provider_name,
                    "attempt": attempt + 1,
                    "latency_ms": latency_ms,
                    "failure_type": failure_type,
                    "error": exc.__class__.__name__,
                },
            )

        except Exception:
            # Preserve the fallback contract for unexpected provider/client errors.
            latency_ms = int((time.time() - start_time) * 1000)
            logger.exception(
                "Unexpected error while calling LLM provider",
                extra={
                    "provider": provider_name,
                    "attempt": attempt + 1,
                    "latency_ms": latency_ms,
                    "failure_type": "unexpected_error",
                },
            )
            return None

        last_failure_type = failure_type

        if attempt < LLM_MAX_RETRIES:
            if metrics_enabled():
                LLM_PROVIDER_RETRIES_TOTAL.labels(
                    provider=provider_name,
                    failure_type=failure_type,
                ).inc()

            sleep_time = LLM_RETRY_BACKOFF * (2**attempt)
            await asyncio.sleep(sleep_time)

    error_message = f"LLM provider request failed after {LLM_MAX_RETRIES + 1} attempts."
    logger.error(
        error_message,
        extra={
            "success": False,
            "error": error_message,
            "provider": provider_name,
            "failure_type": "retries_exhausted",
            "last_failure_type": last_failure_type,
            "retry_suggestion": ("Please retry in a few seconds or switch providers."),
            "fallback_available": True,
        },
    )
    return None


def is_enabled() -> bool:
    """Return whether the LLM provider is configured and enabled."""
    return LLM_ENABLED and bool(LLM_API_KEY)
