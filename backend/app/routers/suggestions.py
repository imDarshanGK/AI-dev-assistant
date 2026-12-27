"""Suggestions router — POST /suggestions/"""

from fastapi import APIRouter

from ..observability import ENDPOINT_SUGGESTIONS, observe_analyze_latency
from ..schemas import CodeRequest, SuggestionsResponse
from ..services.code_assistant import detect_language, run_suggestions
from .shared import prepare_code_request

router = APIRouter()


@router.post(
    "/", response_model=SuggestionsResponse, summary="Get improvement suggestions"
)
async def suggest(req: CodeRequest):
    code, language_hint = prepare_code_request(req)

    with observe_analyze_latency(ENDPOINT_SUGGESTIONS):
        lang = detect_language(code, language_hint)
        return run_suggestions(code, lang)
