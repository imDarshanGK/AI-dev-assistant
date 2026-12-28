"""Suggestions router — POST /suggestions/"""

from fastapi import APIRouter, HTTPException

from ..observability import ENDPOINT_SUGGESTIONS, observe_analyze_latency
from ..sanitize import sanitize_code_input, sanitize_language_hint
from ..schemas import CodeRequest, SuggestionsResponse
from ..services.code_assistant import detect_language, run_suggestions

router = APIRouter()


@router.post(
    "/", response_model=SuggestionsResponse, summary="Get improvement suggestions"
)
async def suggest(req: CodeRequest):
    with observe_analyze_latency(ENDPOINT_SUGGESTIONS):
        code = sanitize_code_input(req.code).strip()
        if not code:
            raise HTTPException(status_code=422, detail="code must not be empty")
        language_hint = sanitize_language_hint(req.language)
        lang = detect_language(code, language_hint)
        return run_suggestions(code, lang)
