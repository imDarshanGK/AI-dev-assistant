"""Explanation router — POST /explanation/"""

import logging
import time

from fastapi import APIRouter, HTTPException

from ..observability import ENDPOINT_EXPLANATION, observe_analyze_latency
from ..sanitize import sanitize_code_input, sanitize_language_hint
from ..schemas import CodeRequest, ExplanationResponse
from ..services.code_assistant import detect_language, run_explanation

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/", response_model=ExplanationResponse, summary="Explain code in plain English"
)
async def explain(req: CodeRequest):
    code = sanitize_code_input(req.code).strip()
    start = time.perf_counter()
    if not code:
        duration_ms = (time.perf_counter() - start) * 1000.0
        logger.warning(
            "explanation_request_rejected reason=empty_code code_length=%d duration_ms=%.2f",
            len(code),
            duration_ms,
        )
        raise HTTPException(status_code=422, detail="code must not be empty")
    language_hint = sanitize_language_hint(req.language)

    with observe_analyze_latency(ENDPOINT_EXPLANATION):
        try:
            lang = detect_language(code, language_hint)
            result = run_explanation(code, lang)
        except HTTPException:
            raise
        except TimeoutError as exc:
            duration_ms = (time.perf_counter() - start) * 1000.0
            logger.error(
                "explanation_timed_out language_hint=%s error_type=%s code_length=%d duration_ms=%.2f",
                language_hint or "none",
                type(exc).__name__,
                len(code),
                duration_ms,
            )
            raise HTTPException(
                status_code=504,
                detail="Explanation analysis timed out.",
            ) from exc
        except ValueError as exc:
            duration_ms = (time.perf_counter() - start) * 1000.0
            logger.warning(
                "explanation_invalid_input language_hint=%s error_type=%s code_length=%d duration_ms=%.2f",
                language_hint or "none",
                type(exc).__name__,
                len(code),
                duration_ms,
            )
            detail = str(exc).strip() or "Invalid input for explanation analysis."
            raise HTTPException(status_code=422, detail=detail) from exc
        except Exception as exc:
            duration_ms = (time.perf_counter() - start) * 1000.0
            logger.exception(
                "explanation_failed language_hint=%s error_type=%s code_length=%d duration_ms=%.2f",
                language_hint or "none",
                type(exc).__name__,
                len(code),
                duration_ms,
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to generate code explanation.",
            ) from exc

        if not isinstance(result, dict):
            duration_ms = (time.perf_counter() - start) * 1000.0
            logger.error(
                "explanation_invalid_response_shape result_type=%s code_length=%d duration_ms=%.2f",
                type(result).__name__,
                len(code),
                duration_ms,
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to generate code explanation.",
            )
        duration_ms = (time.perf_counter() - start) * 1000.0
        lang = result.get("language", language_hint or "none")
        logger.info(
            "explanation_completed language=%s code_length=%d duration_ms=%.2f",
            lang,
            len(code),
            duration_ms,
        )
        return result
