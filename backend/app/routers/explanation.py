"""Explanation router — POST /explanation/"""

import logging
import time

from fastapi import APIRouter

from ..observability import ENDPOINT_EXPLANATION, observe_analyze_latency
from ..schemas import CodeRequest, ExplanationResponse
from ..services.code_assistant import detect_language, run_explanation
from ._code_endpoint import execute_code_analysis, extract_sanitized_code

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post(
    "/", response_model=ExplanationResponse, summary="Explain code in plain English"
)
async def explain(req: CodeRequest):
    start = time.perf_counter()
    code, language_hint = extract_sanitized_code(
        req,
        logger,
        rejected_event="explanation_request_rejected",
        start_time=start,
    )

    with observe_analyze_latency(ENDPOINT_EXPLANATION):
        return execute_code_analysis(
            code=code,
            language_hint=language_hint,
            detect_fn=detect_language,
            run_fn=run_explanation,
            router_logger=logger,
            prefix="explanation",
            timeout_detail="Explanation analysis timed out.",
            invalid_detail="Invalid input for explanation analysis.",
            failure_detail="Failed to generate code explanation.",
            start_time=start,
        )
