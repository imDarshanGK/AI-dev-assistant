from __future__ import annotations

import asyncio
import importlib
import os
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app import main as app_main
from app.services.cache import cache
from app.services.llm_analysis import LLMAnalysisClient, LLMAnalysisError

client = TestClient(app_main.app)
SAMPLE_CODE = "def divide(a, b):\n    return a / b\n"


@pytest.fixture(autouse=True)
def _clean_state():
    app_main._request_counts.clear()
    cache.clear_memory()
    yield
    app_main._request_counts.clear()
    cache.clear_memory()


def test_config_parses_float_and_rejects_non_positive_timeout(monkeypatch):
    import app.config as cfg

    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "1.75")
    importlib.reload(cfg)
    assert cfg.settings.llm_timeout_seconds == 1.75

    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "0")
    importlib.reload(cfg)
    assert cfg.settings.llm_timeout_seconds == 30.0

    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "-4")
    importlib.reload(cfg)
    assert cfg.settings.llm_timeout_seconds == 30.0

    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    importlib.reload(cfg)


@pytest.mark.asyncio
async def test_ai_provider_uses_configured_and_override_timeouts():
    import app.services.ai_provider as mod

    env = {
        "LLM_ENABLED": "true",
        "LLM_API_KEY": "sk-test",
        "LLM_BASE_URL": "https://openai.com",
        "LLM_MODEL": "gpt-4o-mini",
        "LLM_TIMEOUT_SECONDS": "4.5",
        "LLM_MAX_RETRIES": "0",
    }
    with patch.dict(os.environ, env, clear=False):
        importlib.reload(mod)

    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.json.return_value = {"choices": [{"message": {"content": "ok"}}]}

    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=resp)

    with patch("app.services.ai_provider.httpx.AsyncClient") as mock_cls:
        mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
        mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)

        assert await mod.call_llm("sys", "usr") == "ok"
        assert mock_cls.call_args.kwargs["timeout"] == 4.5

        assert await mod.call_llm("sys", "usr", timeout_seconds=1.25) == "ok"
        assert mock_cls.call_args.kwargs["timeout"] == 1.25


@pytest.mark.asyncio
async def test_llm_analysis_client_aborts_slow_request_and_keeps_error_contract(
    monkeypatch,
):
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_api_key", "sk-test")
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_timeout_seconds", 0.03)
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_max_retries", 0)

    llm_client = LLMAnalysisClient()

    async def slow_handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.25)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "late"}}]}
        )

    transport = httpx.MockTransport(slow_handler)
    real_async_client = httpx.AsyncClient

    def client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    with patch(
        "app.services.llm_analysis.httpx.AsyncClient", side_effect=client_factory
    ):
        with pytest.raises(LLMAnalysisError) as exc_info:
            await llm_client.chat_reply("Explain this", SAMPLE_CODE, [], "beginner")

    assert exc_info.value.error_code == "timeout"
    assert exc_info.value.retryable is True


def test_configured_provider_timeout_falls_back_cleanly_with_stable_shapes(monkeypatch):
    from app.services.llm_analysis import llm_analysis_client

    monkeypatch.setattr("app.services.llm_analysis.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_api_key", "sk-test")
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_model", "gpt-4o-mini")
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_timeout_seconds", 0.05)
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_max_retries", 0)
    llm_analysis_client.api_key = "sk-test"
    llm_analysis_client.model = "gpt-4o-mini"

    timeout_err = LLMAnalysisError(
        "timeout: llm request timed out", error_code="timeout", retryable=True
    )

    with patch.object(
        llm_analysis_client, "_chat_completion", new=AsyncMock(side_effect=timeout_err)
    ):
        # 1) POST /chat falls back to rule-based response shape
        chat_res = client.post(
            "/chat", json={"message": "What is wrong?", "code": SAMPLE_CODE}
        )
        assert chat_res.status_code == 200
        chat_body = chat_res.json()
        assert (
            isinstance(chat_body.get("response"), str)
            and chat_body["response"].strip()
        )

        # 2) POST /chat/message falls back cleanly with stable metadata
        msg_res = client.post(
            "/chat/message",
            json={
                "message": "What is wrong?",
                "code": SAMPLE_CODE,
                "level": "beginner",
            },
        )
        assert msg_res.status_code == 200
        msg_body = msg_res.json()
        assert msg_body["mode"] == "ready+chat_fallback"
        assert msg_body["provider"] == "rule-based"
        assert isinstance(msg_body.get("reply"), str) and msg_body["reply"].strip()

        # 3) POST /analyze/ degrades cleanly with stable analysis shape
        analyze_res = client.post(
            "/analyze/", json={"code": SAMPLE_CODE, "language": "python"}
        )
        assert analyze_res.status_code == 200
        analyze_body = analyze_res.json()
        assert analyze_body["mode"] == "degraded"
        assert analyze_body["provider"] == "rule-based"
        assert analyze_body["optimized_version"] is None
        assert "explanation" in analyze_body
        assert "debugging" in analyze_body
        assert "suggestions" in analyze_body
