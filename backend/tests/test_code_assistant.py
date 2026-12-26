"""Tests for the code assistant service helpers."""

from __future__ import annotations

import os
import sys

import pytest
from app.services.code_assistant import (
    chat_fallback_reply,
    debug_code,
    detect_language,
    full_analysis,
    run_bug_detection,
    run_explanation,
    run_suggestions,
)

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def test_chat_fallback_reply_without_code_returns_retry_prompt() -> None:
    reply = chat_fallback_reply("What does this do?", None, [], "beginner")

    assert "AI service" in reply or "assist" in reply.lower()
    assert "retry" in reply.lower()
    assert "What does this do?" in reply


def test_chat_fallback_reply_with_code_includes_detected_language_and_level() -> None:
    code = "def add(a, b):\n    return a + b\n"
    reply = chat_fallback_reply(
        "Explain this",
        code,
        ["Previous question"],
        "intermediate",
    )

    assert "Python" in reply
    assert "intermediate" in reply.lower()
    assert "You asked: Explain this." in reply
    assert "Recent chat context" in reply


def test_chat_fallback_reply_for_error_query_suggests_common_issues() -> None:
    reply = chat_fallback_reply(
        "Is this code buggy?",
        "def foo():\n    pass\n",
        [],
        "beginner",
    )

    assert "common issues" in reply
    assert "incorrect indentation" in reply or "missing imports" in reply


def test_detect_language_identifies_python() -> None:
    code = "print('HI')"
    result = detect_language(code)

    assert result == "Python"


def test_detect_language_identifies_javascript() -> None:
    code = "const x = 10"
    result = detect_language(code)
    assert result == "JavaScript"


def test_detect_language_identifies_unknown() -> None:
    code = "asdf"
    result = detect_language(code)

    assert result == "Unknown"


def test_run_bug_detection_detects_bare_except() -> None:
    code = """try:
    x = int(input())
except:
    pass"""
    result = run_bug_detection(code, "Python")
    assert len(result) > 0
    assert result[0]["type"] == "Bare Except"
    assert result[0]["severity"] == "warning"
    assert result[0]["line"] == 3


def test_run_bug_detection_returns_empty_for_clean_code() -> None:
    code = "print('HI')"
    result = run_bug_detection(code, "Python")
    assert result == []


def test_run_explanation_identifies_simple_python() -> None:
    code = """def add(a, b):
    return a + b
"""
    result = run_explanation(code, "Python")

    assert result["language"] == "Python"
    assert result["function_count"] == 1
    assert result["class_count"] == 0
    assert result["complexity"] == "Beginner"


def test_debug_code_detects_zero_division() -> None:
    code = "x = 10 / 0"
    result = debug_code(code)

    assert len(result.issues) == 1
    assert result.issues[0].type == "ZeroDivisionError"
    assert result.issues[0].line == 1
    assert result.issues[0].severity == "error"


def test_debug_code_returns_no_issues_for_clean_code() -> None:
    code = "def add(a, b):\n    return a + b\n"
    result = debug_code(code)

    assert len(result.issues) == 0


def test_run_suggestions_detects_improvements() -> None:
    code = "def add(a, b):\n    return a + b"
    result = run_suggestions(code, "Python")
    assert result["overall_score"] == 71
    assert result["grade"] == "C"
    assert "high-priority" in result["next_step"]
    assert len(result["suggestions"]) >= 1
    assert any(s["category"] == "Testing" for s in result["suggestions"])
    assert any(s["category"] == "Type Safety" for s in result["suggestions"])


def test_run_suggestions_returns_no_issues_for_clean_code() -> None:
    code = """import logging

logger = logging.getLogger(__name__)

def add(a: int, b: int) -> int:
    # Add two numbers together
    return a + b

def test_add() -> None:
    assert add(2, 3) == 5
"""
    result = run_suggestions(code, "Python")

    assert result["suggestions"] == []
    assert result["overall_score"] == 100
    assert result["grade"] == "A"


def test_full_analysis_returns_complete_result() -> None:
    code = "def add(a, b):\n    return a + b\n"
    result = full_analysis(code, "python")

    assert result["provider"] == "rule-based"
    assert result["model"] == "qyverix-engine-v3"
    assert result["mode"] == "rule-based"
    assert result["optimized_version"] is None
    assert result["explanation"]["language"] == "Python"
    assert result["explanation"]["function_count"] == 1
    assert result["debugging"]["error_count"] == 0
    assert result["debugging"]["error_count"] == 0
    assert result["debugging"]["code"] == code
    assert isinstance(result["analysis_time_ms"], float)
    assert result["analysis_time_ms"] >= 0
    assert "suggestions" in result
    assert "overall_score" in result["suggestions"]


def test_run_bug_detection_deduplicates_and_formats_snippets() -> None:
    code = "try:\n    x = 1 / 0\nexcept:\n    pass\n"
    issues = run_bug_detection(code, "Python")

    # ZeroDivisionError can be flagged by both AST and regex passes; must appear once per line
    zero_div = [
        i for i in issues if i["type"] == "ZeroDivisionError" and i["line"] == 2
    ]
    assert len(zero_div) == 1
    assert zero_div[0]["code_snippet"] == "x = 1 / 0"
    assert zero_div[0]["code_context"] is not None


def test_run_suggestions_cpp_endl_omits_line_metadata() -> None:
    code = "#include <iostream>\nint main() {\n    for (int i = 0; i < 3; i++) {\n        std::cout << i << std::endl;\n    }\n    return 0;\n}\n"
    result = run_suggestions(code, "C++")

    perf = [s for s in result["suggestions"] if s["category"] == "Performance"]
    assert len(perf) == 1
    assert "line_number" not in perf[0]
    assert perf[0]["priority"] == "medium"


def test_detect_language_respects_explicit_alias_hints() -> None:
    assert detect_language("const x = 1;", "js") == "JavaScript"
    assert detect_language("def foo():\n    return 1\n", "js") == "JavaScript"
    assert detect_language("some plain text", "py") == "Python"


def test_full_analysis_keeps_the_selected_language_and_flags_mismatch() -> None:
    result = full_analysis('print("Hello world")', "javascript")

    assert result["explanation"]["language"] == "JavaScript"
    mismatch = [
        issue
        for issue in result["debugging"]["issues"]
        if issue["type"] == "Language Mismatch"
    ]
    assert len(mismatch) == 1
    assert mismatch[0]["severity"] == "error"


def test_language_mismatch_avoids_flagging_javascript_print_function() -> None:
    code = "function print(value) { console.log(value); }\nprint('hello');"
    issues = run_bug_detection(code, "JavaScript")

    assert not [issue for issue in issues if issue["type"] == "Language Mismatch"]


def test_detect_language_rejects_non_string_code():
    with pytest.raises(ValueError, match="code must be a string"):
        detect_language(None)  # type: ignore[arg-type]


def test_detect_language_rejects_non_string_hint():
    with pytest.raises(ValueError, match="language_hint must be a string"):
        detect_language("print('hi')", hint=123)  # type: ignore[arg-type]


def test_full_analysis_rejects_non_string_code():
    with pytest.raises(ValueError, match="code must be a string"):
        full_analysis(123)  # type: ignore[arg-type]


def test_full_analysis_rejects_non_string_language_hint():
    with pytest.raises(ValueError, match="language_hint must be a string"):
        full_analysis("x = 1", language_hint=["python"])  # type: ignore[arg-type]


def test_detect_language_treats_blank_hint_as_none():
    assert detect_language("print('hello')", hint="   ") == "Python"
