import logging

from fastapi import APIRouter

from ..config import settings
from ..schemas import ChatMessageRequest, ChatMessageResponse, ChatRequest, ChatResponse
from ..services.code_assistant import chat_fallback_reply
from ..services.llm_analysis import LLMAnalysisError, llm_analysis_client

logger = logging.getLogger("ai_assistant.api")

router = APIRouter(prefix="/chat", tags=["Chat"])


@router.post("", response_model=ChatResponse)
async def chat(payload: ChatRequest) -> ChatResponse:
    if llm_analysis_client.enabled:
        try:
            reply = await llm_analysis_client.chat_reply(
                message=payload.message,
                code=payload.code,
                history=payload.history,
                level="intermediate",
            )
            return ChatResponse(response=reply)
        except LLMAnalysisError as exc:
            logger.warning(
                "chat_llm_fallback code=%s status=%s retryable=%s",
                exc.error_code,
                exc.status_code,
                exc.retryable,
            )
        except Exception as exc:
            logger.warning(
                "chat_llm_unexpected_fallback error_type=%s",
                exc.__class__.__name__,
            )

    fallback_reply = chat_fallback_reply(
        message=payload.message,
        code=payload.code,
        history=payload.history,
        level="beginner",
    )
    return ChatResponse(response=fallback_reply)


@router.post("/message", response_model=ChatMessageResponse)
async def chat_message(payload: ChatMessageRequest) -> ChatMessageResponse:
    if llm_analysis_client.enabled:
        try:
            reply = await llm_analysis_client.chat_reply(
                message=payload.message,
                code=payload.code,
                history=payload.history,
                level=payload.level,
            )
            return ChatMessageResponse(
                provider="openai-compatible",
                model=llm_analysis_client.model,
                mode="live-llm",
                reply=reply,
            )
        except LLMAnalysisError as exc:
            logger.warning(
                "chat_message_llm_fallback code=%s status=%s retryable=%s",
                exc.error_code,
                exc.status_code,
                exc.retryable,
            )
        except Exception as exc:
            logger.warning(
                "chat_message_llm_unexpected_fallback error_type=%s",
                exc.__class__.__name__,
            )

    fallback_reply = chat_fallback_reply(
        message=payload.message,
        code=payload.code,
        history=payload.history,
        level=payload.level,
    )

    return ChatMessageResponse(
        provider=settings.ai_provider,
        model=settings.ai_model,
        mode="ready+chat_fallback",
        reply=fallback_reply,
    )
