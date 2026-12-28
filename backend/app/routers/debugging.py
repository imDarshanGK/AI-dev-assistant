"""Debugging router — POST /debugging/"""

import logging
import time

from fastapi import APIRouter, HTTPException

from ..observability import ENDPOINT_DEBUGGING, observe_analyze_latency
from ..sanitize import sanitize_code_input, sanitize_language_hint
from ..schemas import CodeRequest, DebuggingResponse
from ..services.code_assistant import detect_language, run_bug_detection

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/",
    response_model=DebuggingResponse,
    summary="Detect bugs and code issues",
    description=(
        "Runs **40+ static-analysis pattern checks** across Python, JavaScript, TypeScript, Java, and C++.\n\n"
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
        except Exception:
            duration_ms = (time.perf_counter() - start) * 1000.0
            logger.exception(
                "debugging_failed code_length=%d language_hint=%s duration_ms=%.2f",
                len(code),
                language_hint or "none",
                duration_ms,
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to run code debugging.",
            )

        errors = sum(1 for i in issues if i.get("severity") == "error")
        warnings = sum(1 for i in issues if i.get("severity") == "warning")
        infos = sum(1 for i in issues if i.get("severity") == "info")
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
        return {
            "issues": issues,
            "summary": (
                f"Found {len(issues)} issue(s): {errors} error(s), {warnings} warning(s), {infos} info."
                if issues
                else "✅ No issues detected!"
            ),
            "clean": len(issues) == 0,
            "error_count": errors,
            "warning_count": warnings,
            "info_count": infos,
            "code": code,
        }
