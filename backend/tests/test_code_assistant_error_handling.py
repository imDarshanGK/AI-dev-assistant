"""Error-handling tests for backend/app/services/code_assistant.py."""

from __future__ import annotations

import ast
import logging
import os
import sys
from unittest.mock import AsyncMock, patch

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.services import code_assistant  # noqa: E402


def test_source_syntax_issue_degrades_on_parser_and_encoding_errors(
    monkeypatch, caplog
):
    class _BrokenParser:
        def __init__(self, _lang):
            pass

        def parse(self, _raw: bytes):
            raise RuntimeError("SECRET_PARSER_FAILURE")

    monkeypatch.setattr(code_assistant, "Parser", _BrokenParser)

    with caplog.at_level(logging.WARNING, logger="ai_assistant.api"):
        issue = code_assistant._source_syntax_issue(
            "const secret_var = 1;", "JavaScript"
        )
        bad_unicode_issue = code_assistant._source_syntax_issue(
            "const s = '\ud800';", "JavaScript"
        )

    assert issue is None
    assert bad_unicode_issue is None
    assert any(
        "tree_sitter_syntax_check_failed language=JavaScript error_type=RuntimeError"
        in r.message
        for r in caplog.records
    )
    assert any(
        "tree_sitter_syntax_check_failed language=JavaScript error_type=UnicodeEncodeError"
        in r.message
        for r in caplog.records
    )
    assert "SECRET_PARSER_FAILURE" not in caplog.text
    assert "secret_var" not in caplog.text


def test_run_bug_detection_tolerates_detector_and_syntax_check_failures(
    monkeypatch, caplog
):
    monkeypatch.setattr(
        code_assistant,
        "_source_syntax_issue",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setitem(
        code_assistant._BUG_DETECTORS,
        "await_without_try_catch",
        lambda _code: (_ for _ in ()).throw(RuntimeError("DETECTOR_BOOM")),
    )

    with caplog.at_level(logging.WARNING, logger="ai_assistant.api"):
        issues = code_assistant.run_bug_detection(
            "async function f() { await fetch('/api'); }",
            "JavaScript",
        )

    assert isinstance(issues, list)
    assert any(
        "bug_detector_failed detector=await_without_try_catch error_type=RuntimeError"
        in r.message
        for r in caplog.records
    )
    assert "DETECTOR_BOOM" not in caplog.text


def test_run_python_analyzer_handles_non_callable_and_non_list(caplog):
    with caplog.at_level(logging.WARNING, logger="ai_assistant.api"):
        assert code_assistant._run_python_analyzer(None, "x = 1") == []
        assert code_assistant._run_python_analyzer(lambda _code: "bad", "x = 1") == []

    assert any(
        "python_ast_analysis_failed analyzer=invalid" in r.message
        for r in caplog.records
    )
    assert any(
        "python_ast_analysis_invalid_result" in r.message for r in caplog.records
    )


def test_debug_code_handles_parse_recursion_or_value_error(monkeypatch, caplog):
    def _fail_parse(_code):
        raise RecursionError("DEEP_INTERNAL_TREE")

    monkeypatch.setattr(ast, "parse", _fail_parse)

    with caplog.at_level(logging.WARNING, logger="ai_assistant.api"):
        result = code_assistant.debug_code("x = 1", "Python")

    assert result.issues == []
    assert result.summary == "Unable to parse source AST cleanly"
    assert any(
        "debug_code_parse_failed error_type=RecursionError" in r.message
        for r in caplog.records
    )
    assert "DEEP_INTERNAL_TREE" not in caplog.text


@pytest.mark.asyncio
async def test_hybrid_analysis_unexpected_error_does_not_log_secret(
    monkeypatch, caplog
):
    monkeypatch.setattr(
        type(code_assistant.llm_analysis_client),
        "enabled",
        property(lambda self: True),
    )

    with (
        caplog.at_level(logging.WARNING, logger="ai_assistant.api"),
        patch.object(
            code_assistant.llm_analysis_client,
            "analyze_code_structured",
            new=AsyncMock(side_effect=RuntimeError("SECRET_UPSTREAM_TOKEN_XYZ")),
        ),
    ):
        result = await code_assistant.hybrid_analysis("x = 1\n", "python")

    assert result["mode"] == "degraded"
    assert any(
        "hybrid_analysis_unexpected_error error_type=RuntimeError" in r.message
        for r in caplog.records
    )
    assert "SECRET_UPSTREAM_TOKEN_XYZ" not in caplog.text
