"""Suggestions router ? POST /suggestions/"""

import logging

from fastapi import APIRouter, HTTPException

from ..observability import ENDPOINT_SUGGESTIONS, observe_analyze_latency
from ..schemas import CodeRequest, SuggestionsResponse
from ..services.code_assistant import detect_language, run_suggestions

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/", response_model=SuggestionsResponse, summary="Get improvement suggestions"
)
async def suggest(req: CodeRequest):
    with observe_analyze_latency(ENDPOINT_SUGGESTIONS):
        try:
            lang = detect_language(req.code, req.language)
            return run_suggestions(req.code, lang)
        except Exception:
            logger.exception("Suggestions analysis failed")
            raise HTTPException(
                status_code=500,
                detail="Failed to generate code suggestions.",
            )
