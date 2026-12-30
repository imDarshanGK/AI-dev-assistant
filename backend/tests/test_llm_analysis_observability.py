"""Tests for LLM analysis service observability metrics."""

from __future__ import annotations

import json
import os
import sys
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402
from app.services.llm_analysis import LLMAnalysisClient, LLMAnalysisError  # noqa: E402

client = TestClient(app)


def _valid_structured_json() -> str:
    return json.dumps(
        {
            "explanation": {
                "summary": "adds numbers",
                "key_points": [],
                "beginner_tip": "",
            },
            "debugging": {"issues": [], "quick_checks": []},
            "suggestions": {"suggestions": [], "next_steps": []},
            "complexity": {"time": "O(1)", "space": "O(1)"},
            "optimized_version": "def add(a, b): return a + b",
        }
    )


def _make_llm_response(text: str) -> MagicMock:
    resp = MagicMock()
    resp.json.return_value = {
        "choices": [{"message": {"role": "assistant", "content": text}}]
    }
    resp.raise_for_status = MagicMock()
    return resp


def _patch_httpx_sequence(texts: list[str]):
    responses = [_make_llm_response(t) for t in texts]
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(side_effect=responses)
    patcher = patch("app.services.llm_analysis.httpx.AsyncClient")
    mock_cls = patcher.start()
    mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
    return patcher, mock_client


def _op_count(operation: str, status: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_llm_analysis_operations_total",
            {"operation": operation, "status": status},
        )
        or 0.0
    )


def _duration_count(operation: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_llm_analysis_operation_duration_seconds_count",
            {"operation": operation},
        )
        or 0.0
    )


def _retry_count(operation: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_llm_analysis_retries_total",
            {"operation": operation},
        )
        or 0.0
    )


@pytest.fixture()
def enabled_llm(monkeypatch) -> LLMAnalysisClient:
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_enabled", True)
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_api_key", "sk-test-key")
    monkeypatch.setattr(
        "app.services.llm_analysis.settings.llm_base_url",
        "https://api.openai.com/v1",
    )
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_model", "gpt-4o-mini")
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_timeout_seconds", 30)
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_max_retries", 1)
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_retry_backoff", 0.0)
    return LLMAnalysisClient()


@pytest.fixture()
def disabled_llm(monkeypatch) -> LLMAnalysisClient:
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_enabled", False)
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_api_key", "sk-test-key")
    return LLMAnalysisClient()


@pytest.mark.asyncio
async def test_llm_analysis_success_metrics_and_exposition(enabled_llm, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_sum = _op_count("summarize_code", "success")
    before_sum_dur = _duration_count("summarize_code")
    before_chat = _op_count("chat_reply", "success")
    before_chat_dur = _duration_count("chat_reply")

    patcher, _ = _patch_httpx_sequence(["Short summary", "Helpful reply"])
    try:
        assert await enabled_llm.summarize_code("x = 1", "Python") == "Short summary"
        assert (
            await enabled_llm.chat_reply("What does this do?", "x = 1", [], "beginner")
            == "Helpful reply"
        )
    finally:
        patcher.stop()

    assert _op_count("summarize_code", "success") == before_sum + 1
    assert _duration_count("summarize_code") == before_sum_dur + 1
    assert _op_count("chat_reply", "success") == before_chat + 1
    assert _duration_count("chat_reply") == before_chat_dur + 1

    response = client.get("/metrics")
    assert response.status_code == 200
    body = response.text
    assert "qyverixai_llm_analysis_operations_total" in body
    assert "qyverixai_llm_analysis_operation_duration_seconds" in body
    assert 'operation="summarize_code"' in body
    assert 'operation="chat_reply"' in body


@pytest.mark.asyncio
async def test_llm_structured_retry_then_success_records_metrics(
    enabled_llm, monkeypatch
):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_ok = _op_count("analyze_code_structured", "success")
    before_dur = _duration_count("analyze_code_structured")
    before_retries = _retry_count("analyze_code_structured")

    patcher, _ = _patch_httpx_sequence(["not valid json", _valid_structured_json()])
    try:
        result = await enabled_llm.analyze_code_structured("def f(): pass", "Python")
    finally:
        patcher.stop()

    assert "explanation" in result
    assert _op_count("analyze_code_structured", "success") == before_ok + 1
    assert _duration_count("analyze_code_structured") == before_dur + 1
    assert _retry_count("analyze_code_structured") == before_retries + 1


@pytest.mark.asyncio
async def test_llm_structured_exhausted_records_invalid_response(
    enabled_llm, monkeypatch
):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_bad = _op_count("analyze_code_structured", "invalid_response")
    before_dur = _duration_count("analyze_code_structured")
    before_retries = _retry_count("analyze_code_structured")

    patcher, _ = _patch_httpx_sequence(["bad1", "bad2"])
    try:
        with pytest.raises(LLMAnalysisError, match="invalid_json_payload"):
            await enabled_llm.analyze_code_structured("def f(): pass", "Python")
    finally:
        patcher.stop()

    assert _op_count("analyze_code_structured", "invalid_response") == before_bad + 1
    assert _duration_count("analyze_code_structured") == before_dur + 1
    assert _retry_count("analyze_code_structured") == before_retries + 1


@pytest.mark.asyncio
async def test_llm_disabled_and_invalid_input_skip_duration(enabled_llm, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_disabled = _op_count("summarize_code", "disabled")
    before_invalid = _op_count("summarize_code", "invalid_input")
    before_dur = _duration_count("summarize_code")

    with pytest.raises(LLMAnalysisError, match="invalid_input"):
        await enabled_llm.summarize_code("   ", "Python")

    monkeypatch.setattr("app.services.llm_analysis.settings.llm_enabled", False)
    with pytest.raises(LLMAnalysisError, match="llm_disabled"):
        await enabled_llm.summarize_code("x = 1", "Python")

    assert _op_count("summarize_code", "disabled") == before_disabled + 1
    assert _op_count("summarize_code", "invalid_input") == before_invalid + 1
    assert _duration_count("summarize_code") == before_dur


@pytest.mark.asyncio
async def test_llm_analysis_observability_metrics_disabled(enabled_llm, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")

    before_ok = _op_count("summarize_code", "success")
    before_disabled = _op_count("summarize_code", "disabled")
    before_dur = _duration_count("summarize_code")

    patcher, _ = _patch_httpx_sequence(["Short summary"])
    try:
        assert await enabled_llm.summarize_code("x = 1", "Python") == "Short summary"
    finally:
        patcher.stop()

    monkeypatch.setattr("app.services.llm_analysis.settings.llm_enabled", False)
    with pytest.raises(LLMAnalysisError, match="llm_disabled"):
        await enabled_llm.summarize_code("x = 1", "Python")

    assert _op_count("summarize_code", "success") == before_ok
    assert _op_count("summarize_code", "disabled") == before_disabled
    assert _duration_count("summarize_code") == before_dur

    assert client.get("/metrics").status_code == 404


def _provider_latency_count(provider: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_llm_provider_request_duration_seconds_count",
            {"provider": provider},
        )
        or 0.0
    )


@pytest.mark.asyncio
async def test_provider_latency_records_success(enabled_llm, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = _provider_latency_count("openai")
    patcher, mock_client = _patch_httpx_sequence(["ok"])

    try:
        await enabled_llm._chat_completion(
            [
                {"role": "system", "content": "system"},
                {"role": "user", "content": "user"},
            ]
        )
    finally:
        patcher.stop()

    assert mock_client.post.await_count == 1
    assert _provider_latency_count("openai") == before + 1


@pytest.mark.asyncio
async def test_provider_latency_respects_metrics_disabled(enabled_llm, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    before = _provider_latency_count("openai")
    patcher, mock_client = _patch_httpx_sequence(["ok"])

    try:
        await enabled_llm._chat_completion(
            [
                {"role": "system", "content": "system"},
                {"role": "user", "content": "user"},
            ]
        )
    finally:
        patcher.stop()

    assert mock_client.post.await_count == 1
    assert _provider_latency_count("openai") == before
