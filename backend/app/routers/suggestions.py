"""Suggestions router — POST /suggestions/"""

import logging

from fastapi import APIRouter, HTTPException

from ..observability import ENDPOINT_SUGGESTIONS, observe_analyze_latency
from ..sanitize import sanitize_code_input, sanitize_language_hint
from ..schemas import CodeRequest, SuggestionsResponse
from ..services.code_assistant import detect_language, run_suggestions

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/", response_model=SuggestionsResponse, summary="Get improvement suggestions"
)
async def suggest(req: CodeRequest):
    with observe_analyze_latency(ENDPOINT_SUGGESTIONS):
        code = sanitize_code_input(req.code).strip()
        if not code:
            logger.warning("suggestions_request_rejected reason=empty_code")
            raise HTTPException(status_code=422, detail="code must not be empty")
        language_hint = sanitize_language_hint(req.language)

        try:
            lang = detect_language(code, language_hint)
            result = run_suggestions(code, lang)
        except HTTPException:
            raise
        except TimeoutError as exc:
            logger.error(
                "suggestions_timed_out language_hint=%s error_type=%s",
                language_hint or "none",
                type(exc).__name__,
            )
            raise HTTPException(
                status_code=504,
                detail="Suggestions analysis timed out.",
            ) from exc
        except ValueError as exc:
            logger.warning(
                "suggestions_invalid_input language_hint=%s error_type=%s",
                language_hint or "none",
                type(exc).__name__,
            )
            detail = str(exc).strip() or "Invalid input for suggestions analysis."
            raise HTTPException(status_code=422, detail=detail) from exc
        except Exception as exc:
            logger.exception(
                "suggestions_failed language_hint=%s error_type=%s",
                language_hint or "none",
                type(exc).__name__,
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to generate improvement suggestions.",
            ) from exc

        if not isinstance(result, dict):
            logger.error(
                "suggestions_invalid_response_shape result_type=%s",
                type(result).__name__,
            )
            raise HTTPException(
                status_code=500,
                detail="Failed to generate improvement suggestions.",
            )

        return result
