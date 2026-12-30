"""Unit tests for extracted shared helpers in backend/app/services/llm_analysis.py."""

from __future__ import annotations

import pytest
from app.services.llm_analysis import LLMAnalysisClient, LLMAnalysisError


def test_unexpected_error_wraps_exception_as_non_retryable():
    err = LLMAnalysisClient._unexpected_error(RuntimeError("boom"))
    assert isinstance(err, LLMAnalysisError)
    assert err.error_code == "unexpected_error"
    assert err.retryable is False
    assert "RuntimeError" in str(err)


def test_build_code_messages_wraps_user_code_with_xml_delimiters():
    messages = LLMAnalysisClient._build_code_messages(
        "system instructions", "Python", "x = 1"
    )
    assert len(messages) == 2
    assert messages[0] == {"role": "system", "content": "system instructions"}
    assert messages[1]["role"] == "user"
    assert "Language guess: Python" in messages[1]["content"]
    assert "<user_code>\nx = 1\n</user_code>" in messages[1]["content"]


def test_ensure_enabled_raises_when_disabled(monkeypatch):
    monkeypatch.setattr("app.services.llm_analysis.settings.llm_enabled", False)
    client = LLMAnalysisClient()
    with pytest.raises(LLMAnalysisError, match="llm_disabled") as exc_info:
        client._ensure_enabled("summarize_code")
    assert exc_info.value.error_code == "llm_disabled"


def test_prepare_code_inputs_escapes_closing_tags():
    client = LLMAnalysisClient()
    safe_code, safe_lang = client._prepare_code_inputs(
        "summarize_code", "x = '</user_code>'", "Python\n"
    )
    assert "&lt;/user_code&gt;" in safe_code
    assert safe_lang == "Python"
