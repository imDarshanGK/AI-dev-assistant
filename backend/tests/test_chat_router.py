"""Regression tests for the chat router."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from app.routers import chat as chat_router
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(chat_router.router)
    return TestClient(app)


@pytest.mark.parametrize(
    "endpoint,level",
    [
        ("/chat", "intermediate"),
        ("/chat/message", "advanced"),
    ],
)
def test_chat_live_llm_success(client, monkeypatch, endpoint, level):
    llm = SimpleNamespace(
        enabled=True,
        model="test-model",
        chat_reply=AsyncMock(return_value="Live reply"),
    )
    fallback = Mock()

    monkeypatch.setattr(chat_router, "llm_analysis_client", llm)
    monkeypatch.setattr(chat_router, "chat_fallback_reply", fallback)

    payload = {
        "message": "Explain this code",
        "code": "print(1)",
        "history": ["Previous question"],
    }
    if endpoint == "/chat/message":
        payload["level"] = level

    response = client.post(endpoint, json=payload)

    assert response.status_code == 200

    if endpoint == "/chat":
        assert response.json() == {"response": "Live reply"}
    else:
        assert response.json() == {
            "provider": "openai-compatible",
            "model": "test-model",
            "mode": "live-llm",
            "reply": "Live reply",
        }

    llm.chat_reply.assert_awaited_once_with(
        message=payload["message"],
        code=payload["code"],
        history=payload["history"],
        level=level,
    )
    fallback.assert_not_called()


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/message"])
@pytest.mark.parametrize("enabled", [False, True])
def test_chat_fallback(client, monkeypatch, endpoint, enabled):
    llm = SimpleNamespace(
        enabled=enabled,
        model="test-model",
        chat_reply=AsyncMock(side_effect=RuntimeError("LLM unavailable")),
    )
    fallback = Mock(return_value="Fallback reply")

    monkeypatch.setattr(chat_router, "llm_analysis_client", llm)
    monkeypatch.setattr(chat_router, "chat_fallback_reply", fallback)

    payload = {"message": "Explain this code"}
    level = "beginner"

    if endpoint == "/chat/message":
        level = "advanced"
        payload["level"] = level

    response = client.post(endpoint, json=payload)

    assert response.status_code == 200

    if endpoint == "/chat":
        assert response.json() == {"response": "Fallback reply"}
    else:
        assert response.json() == {
            "provider": chat_router.settings.ai_provider,
            "model": chat_router.settings.ai_model,
            "mode": "ready+chat_fallback",
            "reply": "Fallback reply",
        }

    fallback.assert_called_once_with(
        message=payload["message"],
        code=None,
        history=[],
        level=level,
    )

    if enabled:
        llm.chat_reply.assert_awaited_once_with(
            message=payload["message"],
            code=None,
            history=[],
            level="intermediate" if endpoint == "/chat" else level,
        )
    else:
        llm.chat_reply.assert_not_awaited()


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/message"])
@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"message": ""},
        {"message": "a" * 4001},
        {"message": "Hello", "history": ["turn"] * 21},
    ],
    ids=[
        "missing-message",
        "empty-message",
        "oversized-message",
        "oversized-history",
    ],
)
def test_chat_rejects_invalid_requests(
    client, monkeypatch, endpoint, payload
):
    llm = SimpleNamespace(
        enabled=True,
        chat_reply=AsyncMock(),
    )
    fallback = Mock()

    monkeypatch.setattr(chat_router, "llm_analysis_client", llm)
    monkeypatch.setattr(chat_router, "chat_fallback_reply", fallback)

    response = client.post(endpoint, json=payload)

    assert response.status_code == 422
    llm.chat_reply.assert_not_awaited()
    fallback.assert_not_called()


def test_chat_message_with_real_fallback(client, monkeypatch):
    llm = SimpleNamespace(
        enabled=False,
        chat_reply=AsyncMock(),
    )
    monkeypatch.setattr(chat_router, "llm_analysis_client", llm)

    response = client.post(
        "/chat/message",
        json={
            "message": "Explain this",
            "code": "def add(a, b):\n    return a + b\n",
            "history": ["Previous question"],
            "level": "intermediate",
        },
    )

    assert response.status_code == 200

    data = response.json()
    assert data["provider"] == chat_router.settings.ai_provider
    assert data["model"] == chat_router.settings.ai_model
    assert data["mode"] == "ready+chat_fallback"
    assert "Python" in data["reply"]
    assert "intermediate" in data["reply"].lower()
    assert "Recent chat context" in data["reply"]

    llm.chat_reply.assert_not_awaited()
