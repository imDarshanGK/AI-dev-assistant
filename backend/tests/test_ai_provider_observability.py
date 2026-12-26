"""Tests for AI provider service observability metrics."""

from __future__ import annotations

import importlib
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402

client = TestClient(app)


def _make_llm_response(text: str) -> MagicMock:
    resp = MagicMock()
    resp.json.return_value = {
        "choices": [{"message": {"role": "assistant", "content": text}}]
    }
    resp.raise_for_status = MagicMock()
    return resp


def _make_error_response(status_code: int) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code

    mock_response = MagicMock()
    mock_response.status_code = status_code

    resp.raise_for_status.side_effect = httpx.HTTPStatusError(
        message=f"HTTP {status_code}",
        request=MagicMock(),
        response=mock_response,
    )
    return resp


def _patch_client_sequence(outcomes: list):
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(side_effect=outcomes)
    patcher = patch("app.services.ai_provider.httpx.AsyncClient")
    mock_cls = patcher.start()
    mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
    return patcher, mock_client


def _reload_ai_provider(env: dict[str, str]):
    with patch.dict(os.environ, env, clear=False):
        import app.services.ai_provider as mod

        importlib.reload(mod)
        return mod


def _request_count(provider: str, status: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_ai_provider_requests_total",
            {"provider": provider, "status": status},
        )
        or 0.0
    )


def _duration_count(provider: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_ai_provider_request_duration_seconds_count",
            {"provider": provider},
        )
        or 0.0
    )


def _retry_count(provider: str, failure_type: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_llm_provider_retries_total",
            {"provider": provider, "failure_type": failure_type},
        )
        or 0.0
    )


@pytest.fixture(autouse=True)
def _restore_ai_provider_module():
    yield
    import app.services.ai_provider as mod

    importlib.reload(mod)


@pytest.fixture()
def openai_env() -> dict[str, str]:
    return {
        "LLM_ENABLED": "true",
        "LLM_API_KEY": "sk-test-key",
        "LLM_BASE_URL": "https://api.openai.com/v1",
        "LLM_MODEL": "gpt-4o-mini",
        "LLM_TIMEOUT_SECONDS": "30",
        "LLM_MAX_RETRIES": "3",
        "LLM_RETRY_BACKOFF": "0",
    }


@pytest.fixture()
def groq_env() -> dict[str, str]:
    return {
        "LLM_ENABLED": "true",
        "LLM_API_KEY": "gsk_test_key",
        "LLM_BASE_URL": "https://api.groq.com/openai/v1",
        "LLM_MODEL": "llama3-8b-8192",
        "LLM_TIMEOUT_SECONDS": "30",
        "LLM_MAX_RETRIES": "1",
        "LLM_RETRY_BACKOFF": "0",
    }


@pytest.mark.asyncio
async def test_ai_provider_success_records_request_and_duration_and_exposes_metrics(
    openai_env, monkeypatch
):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    mod = _reload_ai_provider(openai_env)

    before_req = _request_count("openai", "success")
    before_dur = _duration_count("openai")
    patcher, _ = _patch_client_sequence([_make_llm_response("hello")])
    try:
        result = await mod.call_llm("sys", "usr")
    finally:
        patcher.stop()

    assert result == "hello"
    assert _request_count("openai", "success") == before_req + 1
    assert _duration_count("openai") == before_dur + 1

    response = client.get("/metrics")
    assert response.status_code == 200
    body = response.text
    assert "qyverixai_ai_provider_requests_total" in body
    assert "qyverixai_ai_provider_request_duration_seconds" in body
    assert 'provider="openai"' in body
    assert 'status="success"' in body


@pytest.mark.asyncio
async def test_ai_provider_disabled_records_disabled_without_duration(
    openai_env, monkeypatch
):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    mod = _reload_ai_provider({**openai_env, "LLM_ENABLED": "false"})

    before_req = _request_count("openai", "disabled")
    before_dur = _duration_count("openai")

    result = await mod.call_llm("sys", "usr")

    assert result is None
    assert _request_count("openai", "disabled") == before_req + 1
    assert _duration_count("openai") == before_dur


@pytest.mark.asyncio
async def test_ai_provider_client_error_records_client_error(openai_env, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    mod = _reload_ai_provider(openai_env)

    before_req = _request_count("openai", "client_error")
    before_dur = _duration_count("openai")
    patcher, _ = _patch_client_sequence([_make_error_response(401)])
    try:
        result = await mod.call_llm("sys", "usr")
    finally:
        patcher.stop()

    assert result is None
    assert _request_count("openai", "client_error") == before_req + 1
    assert _duration_count("openai") == before_dur + 1


@pytest.mark.asyncio
async def test_ai_provider_retries_exhausted_records_terminal_failure(
    groq_env, monkeypatch
):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    mod = _reload_ai_provider(groq_env)

    before_req = _request_count("groq", "retries_exhausted")
    before_dur = _duration_count("groq")
    before_retry = _retry_count("groq", "http_error")
    patcher, _ = _patch_client_sequence(
        [_make_error_response(503), _make_error_response(503)]
    )
    try:
        result = await mod.call_llm("sys", "usr")
    finally:
        patcher.stop()

    assert result is None
    assert _request_count("groq", "retries_exhausted") == before_req + 1
    assert _duration_count("groq") == before_dur + 1
    assert _retry_count("groq", "http_error") == before_retry + 1


@pytest.mark.asyncio
async def test_ai_provider_unexpected_error_records_malformed_payload(
    openai_env, monkeypatch
):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    mod = _reload_ai_provider(openai_env)

    resp = MagicMock()
    resp.raise_for_status = MagicMock()
    resp.json.return_value = {"choices": []}

    before_err = _request_count("openai", "unexpected_error")
    before_success = _request_count("openai", "success")
    before_dur = _duration_count("openai")
    patcher, _ = _patch_client_sequence([resp])
    try:
        result = await mod.call_llm("sys", "usr")
    finally:
        patcher.stop()

    assert result is None
    assert _request_count("openai", "unexpected_error") == before_err + 1
    assert _request_count("openai", "success") == before_success
    assert _duration_count("openai") == before_dur + 1


@pytest.mark.asyncio
async def test_ai_provider_observability_metrics_disabled(openai_env, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    mod = _reload_ai_provider(openai_env)

    before_success = _request_count("openai", "success")
    before_disabled = _request_count("openai", "disabled")
    before_dur = _duration_count("openai")

    patcher, _ = _patch_client_sequence([_make_llm_response("hello")])
    try:
        result = await mod.call_llm("sys", "usr")
    finally:
        patcher.stop()
    assert result == "hello"

    disabled_mod = _reload_ai_provider({**openai_env, "LLM_ENABLED": "false"})
    assert await disabled_mod.call_llm("sys", "usr") is None

    assert _request_count("openai", "success") == before_success
    assert _request_count("openai", "disabled") == before_disabled
    assert _duration_count("openai") == before_dur

    response = client.get("/metrics")
    assert response.status_code == 404
