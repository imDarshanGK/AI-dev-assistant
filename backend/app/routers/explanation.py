"""Explanation router — POST /explanation/"""

import logging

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
    if not code:
        raise HTTPException(status_code=422, detail="code must not be empty")
    language_hint = sanitize_language_hint(req.language)

    with observe_analyze_latency(ENDPOINT_EXPLANATION):
        try:
            lang = detect_language(code, language_hint)
            return run_explanation(code, lang)
        except Exception:
            logger.exception("Explanation analysis failed")
            raise HTTPException(
                status_code=500,
                detail="Failed to generate code explanation.",
            )
