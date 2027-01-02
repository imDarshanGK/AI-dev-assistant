"""Shared request-sanitization, execution, and error-mapping helpers for code analysis routers."""

from __future__ import annotations

import logging
from collections.abc import Callable

from fastapi import HTTPException

from ..sanitize import sanitize_code_input, sanitize_language_hint
from ..schemas import CodeRequest


def extract_sanitized_code(
    req: CodeRequest,
    router_logger: logging.Logger,
    *,
    rejected_event: str,
) -> tuple[str, str | None]:
    """Sanitize incoming code/language fields and reject empty code with 422."""
    code = sanitize_code_input(req.code).strip()
    if not code:
        router_logger.warning("%s reason=empty_code", rejected_event)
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
) -> HTTPException:
    """Map an analysis exception to a safe HTTPException and emit structured logs."""
    if isinstance(exc, HTTPException):
        return exc

    hint_label = language_hint or "none"
    err_type = type(exc).__name__

    if isinstance(exc, TimeoutError):
        router_logger.error(
            "%s_timed_out language_hint=%s error_type=%s",
            prefix,
            hint_label,
            err_type,
        )
        return HTTPException(status_code=504, detail=timeout_detail)

    if isinstance(exc, ValueError):
        router_logger.warning(
            "%s_invalid_input language_hint=%s error_type=%s",
            prefix,
            hint_label,
            err_type,
        )
        detail = str(exc).strip() or invalid_detail
        return HTTPException(status_code=422, detail=detail)

    router_logger.exception(
        "%s_failed language_hint=%s error_type=%s",
        prefix,
        hint_label,
        err_type,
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
) -> dict:
    """Run language detection and analysis, mapping errors and guarding dict output."""
    try:
        lang = detect_fn(code, language_hint)
        result = run_fn(code, lang)
    except HTTPException:
        raise
    except Exception as exc:
        raise map_code_analysis_error(
            exc,
            router_logger,
            prefix=prefix,
            language_hint=language_hint,
            timeout_detail=timeout_detail,
            invalid_detail=invalid_detail,
            failure_detail=failure_detail,
        ) from exc

    if not isinstance(result, dict):
        router_logger.error(
            "%s_invalid_response_shape result_type=%s",
            prefix,
            type(result).__name__,
        )
        raise HTTPException(status_code=500, detail=failure_detail)

    return result
