"""Shared request-sanitization, execution, and error-mapping helpers for code analysis routers."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from fastapi import HTTPException

from ..sanitize import sanitize_code_input, sanitize_language_hint
from ..schemas import CodeRequest


def extract_sanitized_code(
    req: CodeRequest,
    router_logger: logging.Logger,
    *,
    rejected_event: str,
    start_time: float | None = None,
) -> tuple[str, str | None]:
    """Sanitize incoming code/language fields and reject empty code with 422."""
    start = start_time if start_time is not None else time.perf_counter()
    code = sanitize_code_input(req.code).strip()
    if not code:
        duration_ms = (time.perf_counter() - start) * 1000.0
        router_logger.warning(
            "%s reason=empty_code code_length=%d duration_ms=%.2f",
            rejected_event,
            len(code),
            duration_ms,
        )
        raise HTTPException(status_code=422, detail="code must not be empty")
    return code, sanitize_language_hint(req.language)


def map_code_analysis_error(
    exc: Exception,
    router_logger: logging.Logger,
    *,
    prefix: str,
    language_hint: str | None,
    timeout_detail: str,
    invalid_detail: str,
    failure_detail: str,
    code_length: int = 0,
    duration_ms: float = 0.0,
) -> HTTPException:
    """Map an analysis exception to a safe HTTPException and emit structured logs."""
    if isinstance(exc, HTTPException):
        return exc

    hint_label = language_hint or "none"
    err_type = type(exc).__name__

    if isinstance(exc, TimeoutError):
        router_logger.error(
            "%s_timed_out language_hint=%s error_type=%s code_length=%d duration_ms=%.2f",
            prefix,
            hint_label,
            err_type,
            code_length,
            duration_ms,
        )
        return HTTPException(status_code=504, detail=timeout_detail)

    if isinstance(exc, ValueError):
        router_logger.warning(
            "%s_invalid_input language_hint=%s error_type=%s code_length=%d duration_ms=%.2f",
            prefix,
            hint_label,
            err_type,
            code_length,
            duration_ms,
        )
        detail = str(exc).strip() or invalid_detail
        return HTTPException(status_code=422, detail=detail)

    router_logger.exception(
        "%s_failed language_hint=%s error_type=%s code_length=%d duration_ms=%.2f",
        prefix,
        hint_label,
        err_type,
        code_length,
        duration_ms,
    )
    return HTTPException(status_code=500, detail=failure_detail)


def execute_code_analysis(
    *,
    code: str,
    language_hint: str | None,
    detect_fn: Callable[[str, str | None], str],
    run_fn: Callable[[str, str], dict],
    router_logger: logging.Logger,
    prefix: str,
    timeout_detail: str,
    invalid_detail: str,
    failure_detail: str,
    start_time: float | None = None,
) -> dict:
    """Run language detection and analysis, mapping errors and guarding dict output."""
    start = start_time if start_time is not None else time.perf_counter()
    try:
        lang = detect_fn(code, language_hint)
        result = run_fn(code, lang)
    except HTTPException:
        raise
    except Exception as exc:
        duration_ms = (time.perf_counter() - start) * 1000.0
        raise map_code_analysis_error(
            exc,
            router_logger,
            prefix=prefix,
            language_hint=language_hint,
            timeout_detail=timeout_detail,
            invalid_detail=invalid_detail,
            failure_detail=failure_detail,
            code_length=len(code),
            duration_ms=duration_ms,
        ) from exc

    if not isinstance(result, dict):
        duration_ms = (time.perf_counter() - start) * 1000.0
        router_logger.error(
            "%s_invalid_response_shape result_type=%s code_length=%d duration_ms=%.2f",
            prefix,
            type(result).__name__,
            len(code),
            duration_ms,
        )
        raise HTTPException(status_code=500, detail=failure_detail)

    duration_ms = (time.perf_counter() - start) * 1000.0
    resolved_lang = result.get("language", language_hint or "none")
    router_logger.info(
        "%s_completed language=%s code_length=%d duration_ms=%.2f",
        prefix,
        resolved_lang,
        len(code),
        duration_ms,
    )
    return result
