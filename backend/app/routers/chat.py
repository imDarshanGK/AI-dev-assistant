import logging
import time

from fastapi import APIRouter, HTTPException

from ..config import settings
from ..observability import (
    CHAT_OPERATION_DURATION_SECONDS,
    CHAT_OPERATIONS_TOTAL,
    metrics_enabled,
)
from ..schemas import ChatMessageRequest, ChatMessageResponse, ChatRequest, ChatResponse
from ..services.code_assistant import chat_fallback_reply
from ..services.llm_analysis import LLMAnalysisError, llm_analysis_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["Chat"])

# Maps LLMAnalysisError.error_code to HTTP status codes.
# Codes not listed here fall through to 500.
_LLM_ERROR_STATUS: dict[str, int] = {
    "timeout": 504,
    "connection_error": 503,
    "rate_limited": 503,
    "invalid_input": 422,
    "invalid_configuration": 500,
    "invalid_llm_response": 502,
    "invalid_response": 502,
    "empty_llm_response": 502,
}

# Static detail strings that never leak internal state.
_LLM_ERROR_DETAIL: dict[str, str] = {
    "timeout": "The AI provider did not respond in time.",
    "connection_error": "Could not reach the AI provider.",
    "rate_limited": "AI provider rate limit reached; please retry shortly.",
    "invalid_input": "The request contained invalid input.",
    "invalid_configuration": "Server configuration error.",
    "invalid_llm_response": "The AI provider returned an unexpected response.",
    "invalid_response": "The AI provider returned an unexpected response.",
    "empty_llm_response": "The AI provider returned an empty response.",
}


def _http_error_for(exc: LLMAnalysisError) -> HTTPException:
    """Return a safe HTTPException for a known LLMAnalysisError."""
    code = getattr(exc, "error_code", "") or ""
    status = _LLM_ERROR_STATUS.get(code, 500)
    detail = _LLM_ERROR_DETAIL.get(code, "An unexpected error occurred.")
    return HTTPException(status_code=status, detail=detail)


async def _generate_chat_reply(
    *,
    endpoint: str,
    payload: ChatRequest | ChatMessageRequest,
    llm_level: str,
    fallback_level: str,
) -> tuple[str, str]:
    start = time.perf_counter()
    mode = "fallback"
    outcome = "fallback_only"
    history_count = len(payload.history)

    try:
        if llm_analysis_client.enabled:
            try:
                reply = await llm_analysis_client.chat_reply(
                    message=payload.message,
                    code=payload.code,
                    history=payload.history,
                    level=llm_level,
                )
                mode = "live-llm"
                outcome = "success"
                return reply, mode
            except LLMAnalysisError as exc:
                outcome = "llm_error_fallback"
                logger.warning(
                    "chat_llm_fallback_triggered endpoint=%s error_code=%s",
                    endpoint,
                    getattr(exc, "error_code", "unknown"),
                )

        try:
            fallback_reply = chat_fallback_reply(
                message=payload.message,
                code=payload.code,
                history=payload.history,
                level=fallback_level,
            )
        except LLMAnalysisError as exc:
            outcome = "error"
            logger.warning(
                "chat_fallback_failed endpoint=%s error_code=%s",
                endpoint,
                getattr(exc, "error_code", "unknown"),
            )
            raise _http_error_for(exc) from exc

        return fallback_reply, mode
    except HTTPException:
        raise
    except LLMAnalysisError as exc:
        outcome = "error"
        logger.warning(
            "chat_llm_error_unhandled endpoint=%s error_code=%s",
            endpoint,
            getattr(exc, "error_code", "unknown"),
        )
        raise _http_error_for(exc) from exc
    except Exception:
        outcome = "error"
        logger.exception(
            "chat_request_failed endpoint=%s mode=%s",
            endpoint,
            mode,
        )
        raise HTTPException(status_code=500, detail="An unexpected error occurred.")
    finally:
        elapsed = time.perf_counter() - start
        if outcome != "error":
            duration_ms = elapsed * 1000
            logger.info(
                "chat_request_completed endpoint=%s mode=%s outcome=%s "
                "duration_ms=%.2f history_items=%d",
                endpoint,
                mode,
                outcome,
                duration_ms,
                history_count,
            )
        if metrics_enabled():
            CHAT_OPERATIONS_TOTAL.labels(
                endpoint=endpoint,
                mode=mode,
                outcome=outcome,
            ).inc()
            CHAT_OPERATION_DURATION_SECONDS.labels(
                endpoint=endpoint,
                mode=mode,
            ).observe(elapsed)


@router.post("", response_model=ChatResponse)
async def chat(payload: ChatRequest) -> ChatResponse:
    reply, _ = await _generate_chat_reply(
        endpoint="/chat",
        payload=payload,
        llm_level="intermediate",
        fallback_level="beginner",
    )
    return ChatResponse(response=reply)


@router.post("/message", response_model=ChatMessageResponse)
async def chat_message(payload: ChatMessageRequest) -> ChatMessageResponse:
    reply, mode = await _generate_chat_reply(
        endpoint="/chat/message",
        payload=payload,
        llm_level=payload.level,
        fallback_level=payload.level,
    )
    if mode == "live-llm":
        return ChatMessageResponse(
            provider="openai-compatible",
            model=llm_analysis_client.model,
            mode="live-llm",
            reply=reply,
        )

    return ChatMessageResponse(
        provider=settings.ai_provider,
        model=settings.ai_model,
        mode="ready+chat_fallback",
        reply=reply,
    )
