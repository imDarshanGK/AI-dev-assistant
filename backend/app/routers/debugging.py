"""Debugging router — POST /debugging/"""

import logging
import time

from fastapi import APIRouter, HTTPException

from ..observability import ENDPOINT_DEBUGGING, observe_analyze_latency
from ..sanitize import sanitize_code_input, sanitize_language_hint
from ..schemas import CodeRequest, DebuggingResponse
from ..services.code_assistant import (
    build_debugging_report,
    detect_language,
    run_bug_detection,
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/",
    response_model=DebuggingResponse,
    summary="Detect bugs and code issues",
    description=(
        "Runs rule-based static-analysis checks across supported languages.\n\n"
        "Each detected issue includes:\n"
        "- The **bug pattern name** (e.g. `ZeroDivisionError`, `bare except`, `innerHTML XSS`)\n"
        "- The **exact line number** where it occurs\n"
        "- A **code snippet** of the offending line\n"
        "- A **concrete fix suggestion**\n"
        "- A **severity level**: `error`, `warning`, or `info`\n\n"
        "When no issues are found, `clean` is `true` and `issues` is an empty list.\n\n"
        "**Rate limited** to 30 requests/minute per IP."
    ),
    responses={
        200: {"description": "Analysis completed successfully."},
        422: {
            "description": "Validation error — `code` is missing, empty, or exceeds 50,000 characters."
        },
        429: {
            "description": "Rate limit exceeded — maximum 30 requests/minute per IP. Check the `Retry-After` header."
        },
        500: {"description": "Internal server error."},
    },
)
async def debug(req: CodeRequest):
    for field, value in (("code", req.code), ("language", req.language)):
        if value is None:
            continue
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise HTTPException(
                status_code=422,
                detail=f"{field} must contain valid Unicode",
            ) from exc

    code = sanitize_code_input(req.code).strip()
    if not code:
        logger.warning("debugging_request_rejected reason=empty_code")
        raise HTTPException(status_code=422, detail="code must not be empty")
    language_hint = sanitize_language_hint(req.language)

    start = time.perf_counter()
    with observe_analyze_latency(ENDPOINT_DEBUGGING):
        try:
            lang = detect_language(code, language_hint)
            issues = run_bug_detection(code, lang)
        except HTTPException:
            raise
        except TimeoutError as exc:
            duration_ms = (time.perf_counter() - start) * 1000.0
            logger.error(
                "debugging_timed_out language_hint=%s error_type=%s duration_ms=%.2f",
                language_hint or "none",
                type(exc).__name__,
                duration_ms,
            )
            raise HTTPException(
                status_code=504,
                detail="Debugging analysis timed out.",
            ) from exc
        except ValueError as exc:
            duration_ms = (time.perf_counter() - start) * 1000.0
            logger.warning(
                "debugging_invalid_input language_hint=%s error_type=%s duration_ms=%.2f",
                language_hint or "none",
                type(exc).__name__,
                duration_ms,
            )
            detail = str(exc).strip() or "Invalid input for debugging analysis."
            raise HTTPException(status_code=422, detail=detail) from exc
        except Exception as exc:
            duration_ms = (time.perf_counter() - start) * 1000.0
            logger.exception(
                "debugging_failed code_length=%d language_hint=%s error_type=%s duration_ms=%.2f",
                len(code),
                language_hint or "none",
                type(exc).__name__,
                duration_ms,
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to run code debugging.",
            ) from exc

        if not isinstance(issues, list) or not all(
            isinstance(item, dict) for item in issues
        ):
            logger.error(
                "debugging_invalid_response_shape result_type=%s",
                type(issues).__name__,
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to run code debugging.",
            )

        report = build_debugging_report(code, issues)
        errors = report["error_count"]
        warnings = report["warning_count"]
        infos = report["info_count"]
        duration_ms = (time.perf_counter() - start) * 1000.0
        logger.info(
            "debugging_completed language=%s issues=%d errors=%d "
            "warnings=%d infos=%d duration_ms=%.2f",
            lang,
            len(issues),
            errors,
            warnings,
            infos,
            duration_ms,
        )
        return report
