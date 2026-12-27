"""Explanation router — POST /explanation/"""

import logging

from fastapi import APIRouter, HTTPException

from ..observability import ENDPOINT_EXPLANATION, observe_analyze_latency
from ..schemas import CodeRequest, ExplanationResponse
from ..services.code_assistant import detect_language, run_explanation
from .shared import prepare_code_request

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/", response_model=ExplanationResponse, summary="Explain code in plain English"
)
async def explain(req: CodeRequest):
    # Outside the try block so the 422 is not turned into a 500.
    code, language_hint = prepare_code_request(req)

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
