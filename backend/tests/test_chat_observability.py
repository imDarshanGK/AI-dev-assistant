"""Tests for chat router observability metrics and structured logging."""

from __future__ import annotations

import logging
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import main as app_main  # noqa: E402
from app.observability import CHAT_OPERATIONS_TOTAL  # noqa: E402
from app.routers import chat as chat_router  # noqa: E402

client = TestClient(app_main.app, raise_server_exceptions=False)


class _DisabledLLMClient:
    enabled = False
    model = "disabled"

    async def chat_reply(self, **_kwargs):
        raise AssertionError("chat_reply should not be called when disabled")


class _SuccessLLMClient:
    enabled = True
    model = "test-chat-model"

    async def chat_reply(self, **_kwargs):
        return "Live assistant reply"


class _FailingLLMClient:
    enabled = True
    model = "test-chat-model"

    async def chat_reply(self, **_kwargs):
        raise RuntimeError("upstream failure")


@pytest.fixture(autouse=True)
def _reset_state():
    app_main._request_counts.clear()
    yield
    app_main._request_counts.clear()


def _counter_value(endpoint: str, mode: str, outcome: str) -> float:
    return CHAT_OPERATIONS_TOTAL.labels(
        endpoint=endpoint,
        mode=mode,
        outcome=outcome,
    )._value.get()


def test_chat_fallback_only_records_metrics_and_safe_logs(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setattr(chat_router, "llm_analysis_client", _DisabledLLMClient())

    before = _counter_value("/chat", "fallback", "fallback_only")
    with caplog.at_level(logging.INFO, logger="app.routers.chat"):
        res = client.post(
            "/chat",
            json={
                "message": "SECRET_USER_PROMPT",
                "code": "SECRET_CODE_VALUE = 123\n",
                "history": ["previous turn"],
            },
        )

    assert res.status_code == 200
    assert _counter_value("/chat", "fallback", "fallback_only") == before + 1
    assert any(
        "chat_request_completed endpoint=/chat mode=fallback outcome=fallback_only"
        in r.message
        and "duration_ms=" in r.message
        and "history_items=1" in r.message
        for r in caplog.records
    )
    assert "SECRET_USER_PROMPT" not in caplog.text
    assert "SECRET_CODE_VALUE" not in caplog.text


def test_chat_message_live_llm_records_metrics_and_endpoint(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setattr(chat_router, "llm_analysis_client", _SuccessLLMClient())

    before = _counter_value("/chat/message", "live-llm", "success")
    with caplog.at_level(logging.INFO, logger="app.routers.chat"):
        res = client.post(
            "/chat/message",
            json={"message": "Explain recursion", "level": "advanced"},
        )

    assert res.status_code == 200
    body = res.json()
    assert body["mode"] == "live-llm"
    assert body["reply"] == "Live assistant reply"
    assert _counter_value("/chat/message", "live-llm", "success") == before + 1
    assert any(
        "chat_request_completed endpoint=/chat/message mode=live-llm outcome=success"
        in r.message
        for r in caplog.records
    )

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    assert "qyverixai_chat_operations_total" in metrics_res.text
    assert "qyverixai_chat_operation_duration_seconds" in metrics_res.text


def test_chat_message_llm_failure_logs_warning_and_falls_back(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setattr(chat_router, "llm_analysis_client", _FailingLLMClient())

    before = _counter_value("/chat/message", "fallback", "llm_error_fallback")
    with caplog.at_level(logging.INFO, logger="app.routers.chat"):
        res = client.post(
            "/chat/message",
            json={
                "message": "CONFIDENTIAL_QUESTION",
                "code": "API_KEY_DEMO = 'abc'",
                "level": "beginner",
            },
        )

    assert res.status_code == 200
    assert res.json()["mode"] == "ready+chat_fallback"
    assert (
        _counter_value("/chat/message", "fallback", "llm_error_fallback") == before + 1
    )
    assert any(
        r.levelname == "WARNING"
        and "chat_llm_fallback_triggered endpoint=/chat/message error_type=RuntimeError"
        in r.message
        for r in caplog.records
    )
    assert "CONFIDENTIAL_QUESTION" not in caplog.text
    assert "API_KEY_DEMO" not in caplog.text


def test_chat_metrics_disabled_skips_prometheus(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    monkeypatch.setattr(chat_router, "llm_analysis_client", _DisabledLLMClient())

    before = _counter_value("/chat", "fallback", "fallback_only")
    res = client.post("/chat", json={"message": "hello"})

    assert res.status_code == 200
    assert _counter_value("/chat", "fallback", "fallback_only") == before
    assert client.get("/metrics").status_code == 404


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/message"])
@pytest.mark.parametrize("llm_enabled", [False, True])
def test_chat_fallback_failure_records_error(
    monkeypatch, caplog, endpoint, llm_enabled
):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    llm = _FailingLLMClient() if llm_enabled else _DisabledLLMClient()
    monkeypatch.setattr(chat_router, "llm_analysis_client", llm)

    def failing_fallback(**_kwargs):
        raise ValueError("SECRET_FALLBACK_ERROR")

    monkeypatch.setattr(
        chat_router, "chat_fallback_reply", failing_fallback
    )

    before = _counter_value(endpoint, "fallback", "error")

    with caplog.at_level(logging.INFO, logger="app.routers.chat"):
        res = client.post(endpoint, json={"message": "Explain recursion"})

    assert res.status_code == 500
    assert _counter_value(endpoint, "fallback", "error") == before + 1

    records = [
        record for record in caplog.records
        if record.name == "app.routers.chat"
    ]

    assert any(
        record.levelno == logging.ERROR
        and f"chat_request_failed endpoint={endpoint}" in record.message
        and "error_type=ValueError" in record.message
        for record in records
    )

    assert not any(
        "chat_request_completed" in record.message
        for record in records
    )

    assert "SECRET_FALLBACK_ERROR" not in "\n".join(
        record.message for record in records
    )
