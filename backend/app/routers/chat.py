import logging
import time

from fastapi import APIRouter

from ..config import settings
from ..observability import (
    CHAT_OPERATION_DURATION_SECONDS,
    CHAT_OPERATIONS_TOTAL,
    metrics_enabled,
)
from ..schemas import ChatMessageRequest, ChatMessageResponse, ChatRequest, ChatResponse
from ..services.code_assistant import chat_fallback_reply
from ..services.llm_analysis import llm_analysis_client

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["Chat"])


def _chat_reply_kwargs(
    payload: ChatRequest | ChatMessageRequest,
    level: str,
) -> dict:
    """Build common arguments for live and fallback chat replies."""
    return {
        "message": payload.message,
        "code": payload.code,
        "history": payload.history,
        "level": level,
    }


def _record_chat_completion(
    *,
    endpoint: str,
    mode: str,
    outcome: str,
    elapsed: float,
    history_count: int,
) -> None:
    """Record completion logs and metrics for a chat request."""
    if outcome != "error":
        logger.info(
            "chat_request_completed endpoint=%s mode=%s outcome=%s "
            "duration_ms=%.2f history_items=%d",
            endpoint,
            mode,
            outcome,
            elapsed * 1000,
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
                    **_chat_reply_kwargs(payload, llm_level),
                )
                mode = "live-llm"
                outcome = "success"
                return reply, mode
            except Exception as exc:
                outcome = "llm_error_fallback"
                logger.warning(
                    "chat_llm_fallback_triggered endpoint=%s error_type=%s",
                    endpoint,
                    type(exc).__name__,
                )

        fallback_reply = chat_fallback_reply(
            **_chat_reply_kwargs(payload, fallback_level),
        )
        return fallback_reply, mode
    except Exception as exc:
        outcome = "error"
        duration_ms = (time.perf_counter() - start) * 1000
        logger.error(
            "chat_request_failed endpoint=%s mode=%s error_type=%s duration_ms=%.2f",
            endpoint,
            mode,
            type(exc).__name__,
            duration_ms,
        )
        raise
    finally:
        _record_chat_completion(
            endpoint=endpoint,
            mode=mode,
            outcome=outcome,
            elapsed=time.perf_counter() - start,
            history_count=history_count,
        )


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
