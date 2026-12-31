"""Tests for improved error handling in the chat router (issue #1201).

Covers:
- LLM timeout -> 504
- LLM connection error -> 503
- LLM rate-limited -> 503
- LLM invalid_input -> 422
- LLM invalid_llm_response -> 502
- Fallback also fails (LLMAnalysisError) -> HTTP error, not 500 raw raise
- Unknown error from fallback -> 500 with static detail
- No internal state leaks in any error detail string
"""

from __future__ import annotations

import os
import sys
import types

import pytest
from fastapi import HTTPException as _HTTPException
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# libmagic is a C library used by the file-upload router.
# Stub it out so this test module can be collected on machines without it.
if "magic" not in sys.modules:
    _fake_magic = types.ModuleType("magic")

    class _FakeMagic:
        def __init__(self, *a, **kw):
            pass

        def from_buffer(self, *a, **kw):
            return "application/octet-stream"

    class _FakeMagicException(Exception):
        pass

    _fake_magic.Magic = _FakeMagic  # type: ignore[attr-defined]
    _fake_magic.MagicException = _FakeMagicException  # type: ignore[attr-defined]
    sys.modules["magic"] = _fake_magic

from app import main as app_main  # noqa: E402
from app.routers import chat as chat_router  # noqa: E402
from app.services.llm_analysis import LLMAnalysisError  # noqa: E402

client = TestClient(app_main.app, raise_server_exceptions=False)

_CHAT_PAYLOAD = {"message": "hello", "code": "", "history": []}
_MSG_PAYLOAD = {"message": "hello", "code": "", "history": [], "level": "beginner"}


def _llm_client(error_code: str):
    """Return a stub LLMAnalysisClient that raises LLMAnalysisError with the given code."""

    class _Stub:
        enabled = True
        model = "stub"

        async def chat_reply(self, **_kwargs):
            raise LLMAnalysisError(f"{error_code}: test", error_code=error_code)

    return _Stub()


def _fallback_raiser(error_code: str):
    """Return a function that raises LLMAnalysisError with the given code."""

    def _raise(**_kwargs):
        raise LLMAnalysisError(f"{error_code}: test", error_code=error_code)

    return _raise


def _fallback_unknown_raiser(**_kwargs):
    raise RuntimeError("unexpected internal error details abc123")


# ---------------------------------------------------------------------------
# LLM failure -> fallback succeeds (should return 200)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error_code",
    [
        "timeout",
        "connection_error",
        "rate_limited",
        "invalid_input",
        "invalid_llm_response",
    ],
)
def test_llm_error_falls_back_to_200(monkeypatch, error_code):
    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client(error_code))
    resp = client.post("/chat", json=_CHAT_PAYLOAD)
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# LLM failure -> fallback also fails -> correct HTTP status
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error_code,expected_status",
    [
        ("timeout", 504),
        ("connection_error", 503),
        ("rate_limited", 503),
        ("invalid_input", 422),
        ("invalid_llm_response", 502),
    ],
)
def test_fallback_llm_error_returns_correct_status(
    monkeypatch, error_code, expected_status
):
    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client(error_code))
    monkeypatch.setattr(
        chat_router, "chat_fallback_reply", _fallback_raiser(error_code)
    )
    resp = client.post("/chat", json=_CHAT_PAYLOAD)
    assert resp.status_code == expected_status


def test_fallback_unknown_error_returns_500(monkeypatch):
    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client("timeout"))
    monkeypatch.setattr(chat_router, "chat_fallback_reply", _fallback_unknown_raiser)
    resp = client.post("/chat", json=_CHAT_PAYLOAD)
    assert resp.status_code == 500


# ---------------------------------------------------------------------------
# No internal state leaks in error detail
# ---------------------------------------------------------------------------

_INTERNAL_TOKENS = ["abc123", "traceback", "Traceback", "File ", "line ", "Exception"]


@pytest.mark.parametrize(
    "error_code,expected_status",
    [
        ("timeout", 504),
        ("connection_error", 503),
        ("rate_limited", 503),
        ("invalid_input", 422),
        ("invalid_llm_response", 502),
    ],
)
def test_error_detail_does_not_leak_internals(monkeypatch, error_code, expected_status):
    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client(error_code))
    monkeypatch.setattr(
        chat_router, "chat_fallback_reply", _fallback_raiser(error_code)
    )
    resp = client.post("/chat", json=_CHAT_PAYLOAD)
    assert resp.status_code == expected_status
    body = resp.text
    for token in _INTERNAL_TOKENS:
        assert token not in body, f"Response leaked internal token: {token!r}"


def test_unknown_error_detail_does_not_leak_internals(monkeypatch):
    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client("timeout"))
    monkeypatch.setattr(chat_router, "chat_fallback_reply", _fallback_unknown_raiser)
    resp = client.post("/chat", json=_CHAT_PAYLOAD)
    assert resp.status_code == 500
    body = resp.text
    for token in _INTERNAL_TOKENS:
        assert token not in body, f"Response leaked internal token: {token!r}"


# ---------------------------------------------------------------------------
# /chat/message endpoint
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error_code,expected_status",
    [
        ("timeout", 504),
        ("rate_limited", 503),
    ],
)
def test_chat_message_fallback_error_returns_correct_status(
    monkeypatch, error_code, expected_status
):
    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client(error_code))
    monkeypatch.setattr(
        chat_router, "chat_fallback_reply", _fallback_raiser(error_code)
    )
    resp = client.post("/chat/message", json=_MSG_PAYLOAD)
    assert resp.status_code == expected_status


def test_chat_message_llm_error_falls_back_to_200(monkeypatch):
    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client("timeout"))
    resp = client.post("/chat/message", json=_MSG_PAYLOAD)
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# HTTPException passthrough -- intentional errors (e.g. 404) must not become 500
# ---------------------------------------------------------------------------


def _fallback_http_raiser(status_code: int, detail: str):
    def _raise(**_kwargs):
        raise _HTTPException(status_code=status_code, detail=detail)

    return _raise


def test_intended_http_error_passes_through_unchanged(monkeypatch):
    """An HTTPException raised inside _generate_chat_reply must keep its status."""
    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client("timeout"))
    monkeypatch.setattr(
        chat_router, "chat_fallback_reply", _fallback_http_raiser(404, "not found")
    )
    resp = client.post("/chat", json=_CHAT_PAYLOAD)
    assert resp.status_code == 404


def test_intended_422_passes_through_unchanged(monkeypatch):
    """A 422 HTTPException (not from LLMAnalysisError) must stay 422."""
    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client("timeout"))
    monkeypatch.setattr(
        chat_router, "chat_fallback_reply", _fallback_http_raiser(422, "bad request")
    )
    resp = client.post("/chat", json=_CHAT_PAYLOAD)
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# Secret / sensitive data must never appear in the error response body
# ---------------------------------------------------------------------------

_FAKE_SECRET = "sk-prod-aBcDeFgHiJkL1234567890"


def _llm_client_leaking_secret(secret: str):
    """LLM stub whose error message contains a fake secret."""

    class _Stub:
        enabled = True
        model = "stub"

        async def chat_reply(self, **_kwargs):
            raise LLMAnalysisError(
                f"connection_error: {secret}",
                error_code="connection_error",
            )

    return _Stub()


def test_secret_in_llm_error_does_not_appear_in_response(monkeypatch):
    """Even if the LLM error message contains a secret, the response body must not."""
    monkeypatch.setattr(
        chat_router, "llm_analysis_client", _llm_client_leaking_secret(_FAKE_SECRET)
    )
    monkeypatch.setattr(
        chat_router,
        "chat_fallback_reply",
        _fallback_raiser("connection_error"),
    )
    resp = client.post("/chat", json=_CHAT_PAYLOAD)
    assert resp.status_code == 503
    assert _FAKE_SECRET not in resp.text


def test_secret_in_unknown_error_does_not_appear_in_response(monkeypatch):
    """A RuntimeError whose message contains a secret must not reach the response."""

    def _raiser(**_kwargs):
        raise RuntimeError(f"db timeout key={_FAKE_SECRET}")

    monkeypatch.setattr(chat_router, "llm_analysis_client", _llm_client("timeout"))
    monkeypatch.setattr(chat_router, "chat_fallback_reply", _raiser)
    resp = client.post("/chat", json=_CHAT_PAYLOAD)
    assert resp.status_code == 500
    assert _FAKE_SECRET not in resp.text
