"""
Optional LLM provider layer.
Set LLM_ENABLED=true + LLM_API_KEY in environment to enable.
Compatible with OpenAI, Groq, Together AI, Ollama.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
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
LLM_MAX_RETRY_AFTER = float(os.getenv("LLM_MAX_RETRY_AFTER_SECONDS", "30.0"))

_DURATION_RE = re.compile(
    r"^\s*(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m(?!s))?"
    r"(?:(\d+(?:\.\d+)?)s)?(?:(\d+(?:\.\d+)?)ms)?\s*$",
    re.IGNORECASE,
)
_NON_RETRYABLE_QUOTA_CODES = frozenset(
    {
        "insufficient_quota",
        "billing_hard_limit_reached",
        "quota_exceeded",
    }
)


def _parse_duration_value(raw: str) -> float | None:
    """Parse plain seconds or duration tokens (e.g. '1.5s', '500ms', '1m2s')."""
    text = raw.strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    match = _DURATION_RE.match(text)
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds, millis = match.groups()
    total = 0.0
    if hours:
        total += float(hours) * 3600.0
    if minutes:
        total += float(minutes) * 60.0
    if seconds:
        total += float(seconds)
    if millis:
        total += float(millis) / 1000.0
    return total


def _parse_http_date_seconds(raw: str) -> float | None:
    """Parse an RFC 7231 HTTP-date Retry-After header into delta seconds."""
    try:
        dt = parsedate_to_datetime(raw.strip())
    except (TypeError, ValueError, IndexError, OverflowError):
        return None
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (dt - datetime.now(timezone.utc)).total_seconds()


def parse_retry_after(
    response: httpx.Response | object,
    max_seconds: float = 30.0,
) -> float | None:
    """Extract positive retry delay in seconds from provider rate-limit headers."""
    headers = getattr(response, "headers", None)
    if not headers or not hasattr(headers, "get"):
        return None

    lower_headers: dict[str, object] = {}
    if hasattr(headers, "items"):
        try:
            for k, v in headers.items():
                if isinstance(k, str):
                    lower_headers[k.lower()] = v
        except Exception:
            lower_headers = {}

    def _get_header(name: str) -> str | None:
        val = lower_headers.get(name.lower())
        if val is None:
            val = headers.get(name)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return str(val)
        if isinstance(val, str):
            return val
        return None

    seconds: float | None = None

    raw_retry_after = _get_header("Retry-After")
    if raw_retry_after is not None:
        try:
            seconds = float(raw_retry_after.strip())
        except ValueError:
            seconds = _parse_http_date_seconds(raw_retry_after)

    if seconds is None or seconds <= 0:
        raw_ms = _get_header("retry-after-ms")
        if raw_ms is not None:
            try:
                ms = float(raw_ms.strip())
                if ms > 0:
                    seconds = ms / 1000.0
            except ValueError:
                pass

    if seconds is None or seconds <= 0:
        for header_name in (
            "x-ratelimit-reset-requests",
            "x-ratelimit-reset-tokens",
            "x-ratelimit-reset",
        ):
            raw_reset = _get_header(header_name)
            if raw_reset is None:
                continue
            parsed = _parse_duration_value(raw_reset)
            if parsed is None:
                continue
            if parsed >= 1_000_000_000:
                parsed = parsed - time.time()
            if parsed > 0:
                seconds = parsed
                break

    if seconds is None or seconds <= 0:
        return None
    return min(seconds, max_seconds)


def is_quota_exceeded_response(response: httpx.Response | object) -> bool:
    """Return True when a 429 payload indicates hard billing/quota exhaustion."""
    json_fn = getattr(response, "json", None)
    if not callable(json_fn):
        return False
    try:
        payload = json_fn()
    except Exception:
        return False
    if not isinstance(payload, dict):
        return False
    err = payload.get("error")
    if not isinstance(err, dict):
        return False
    code = str(err.get("code") or "").strip().lower()
    err_type = str(err.get("type") or "").strip().lower()
    return (
        code in _NON_RETRYABLE_QUOTA_CODES or err_type in _NON_RETRYABLE_QUOTA_CODES
    )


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


async def call_llm(system: str, user: str) -> str | None:
    """Return LLM text response or None if disabled/error."""
    if not is_enabled():
        return None

    provider_name = _get_provider_name(LLM_BASE_URL)
    headers = _build_request_headers()
    payload = _build_chat_payload(system, user)

    last_failure_type = "unexpected_error"

    for attempt in range(LLM_MAX_RETRIES + 1):
        start_time = time.time()
        failure_type = "unexpected_error"
        retry_after: float | None = None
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
                return data["choices"][0]["message"]["content"].strip()

        except httpx.HTTPStatusError as e:
            status_code = e.response.status_code
            if status_code == 429:
                if is_quota_exceeded_response(e.response):
                    logger.error(
                        "LLM provider quota exceeded (429)",
                        extra=_build_log_extra(
                            provider_name,
                            attempt,
                            start_time,
                            failure_type="quota_exceeded",
                            retry_suggestion="Check provider billing and quota limits. Fallback available.",
                        ),
                    )
                    return None
                failure_type = "rate_limit"
                retry_after = parse_retry_after(
                    e.response, max_seconds=LLM_MAX_RETRY_AFTER
                )
                extra_fields: dict[str, object] = {"failure_type": failure_type}
                if retry_after is not None:
                    extra_fields["retry_after_seconds"] = retry_after
                logger.warning(
                    "LLM provider rate limit (429)",
                    extra=_build_log_extra(
                        provider_name,
                        attempt,
                        start_time,
                        **extra_fields,
                    ),
                )
            elif status_code >= 500:
                failure_type = "http_error"
                if status_code == 503:
                    retry_after = parse_retry_after(
                        e.response, max_seconds=LLM_MAX_RETRY_AFTER
                    )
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
            return None

        last_failure_type = failure_type
        if attempt < LLM_MAX_RETRIES:
            _record_retry_metric(provider_name, failure_type)
            sleep_time = (
                retry_after
                if retry_after is not None
                else LLM_RETRY_BACKOFF * (2**attempt)
            )
            await asyncio.sleep(sleep_time)

    if last_failure_type == "rate_limit":
        exhausted_error = f"LLM rate limit exceeded after {LLM_MAX_RETRIES} retries."
        retry_suggestion = (
            "Rate limit reached. Wait before retrying or switch providers."
        )
    else:
        exhausted_error = f"Provider timeout after {LLM_MAX_RETRIES} retries."
        retry_suggestion = "Please retry in a few seconds or switch providers."

    logger.error(
        exhausted_error,
        extra={
            "success": False,
            "error": exhausted_error,
            "provider": provider_name,
            "failure_type": "retries_exhausted",
            "last_failure_type": last_failure_type,
            "retry_suggestion": retry_suggestion,
            "fallback_available": True,
        },
    )
    return None


def is_enabled() -> bool:
    return LLM_ENABLED and bool(LLM_API_KEY)
