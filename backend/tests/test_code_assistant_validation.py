"""Input-validation tests for backend.app.services.code_assistant."""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.services import code_assistant  # noqa: E402


@pytest.mark.parametrize("bad_code", [None, 123, b"print(1)", ["x = 1"]])
def test_analysis_functions_reject_non_string_code(bad_code):
    with pytest.raises(ValueError, match="code must be a string"):
        code_assistant.detect_language(bad_code)
    with pytest.raises(ValueError, match="code must be a string"):
        code_assistant.calculate_cyclomatic_complexity(bad_code, "Python")
    with pytest.raises(ValueError, match="code must be a string"):
        code_assistant.estimate_complexity(bad_code)
    with pytest.raises(ValueError, match="code must be a string"):
        code_assistant.run_bug_detection(bad_code, "Python")
    with pytest.raises(ValueError, match="code must be a string"):
        code_assistant.run_suggestions(bad_code, "Python")
    with pytest.raises(ValueError, match="code must be a string"):
        code_assistant.run_explanation(bad_code, "Python")
    with pytest.raises(ValueError, match="code must be a string"):
        code_assistant.debug_code(bad_code)
    with pytest.raises(ValueError, match="code must be a string"):
        code_assistant.full_analysis(bad_code)


@pytest.mark.parametrize("bad_language", [None, 42, "", "   "])
def test_analysis_functions_reject_invalid_language(bad_language):
    with pytest.raises(ValueError, match="language must"):
        code_assistant.calculate_cyclomatic_complexity("x = 1", bad_language)
    with pytest.raises(ValueError, match="language must"):
        code_assistant.run_bug_detection("x = 1", bad_language)
    with pytest.raises(ValueError, match="language must"):
        code_assistant.run_suggestions("x = 1", bad_language)
    with pytest.raises(ValueError, match="language must"):
        code_assistant.run_explanation("x = 1", bad_language)
    with pytest.raises(ValueError, match="language must"):
        code_assistant.debug_code("x = 1", bad_language)


def test_chat_fallback_reply_validates_inputs():
    with pytest.raises(ValueError, match="message must be a string"):
        code_assistant.chat_fallback_reply(None, "x = 1", [], "beginner")

    with pytest.raises(ValueError, match="code must be a string or None"):
        code_assistant.chat_fallback_reply("hi", 123, [], "beginner")

    with pytest.raises(ValueError, match="history must be a list of strings"):
        code_assistant.chat_fallback_reply("hi", None, "not-a-list", "beginner")

    with pytest.raises(ValueError, match="history must be a list of strings"):
        code_assistant.chat_fallback_reply("hi", None, [123], "beginner")

    with pytest.raises(ValueError, match="level must be a non-empty string"):
        code_assistant.chat_fallback_reply("hi", None, [], "   ")


def test_language_parameter_is_trimmed_when_valid():
    explanation = code_assistant.run_explanation("x = 1\n", "  Python  ")
    assert explanation["language"] == "Python"
