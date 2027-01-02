"""Regression tests for AST analyzer contracts and edge cases."""

import ast
import logging
import tokenize

import pytest
from app.services import ast_analyzer, code_assistant
from app.services.ast_analyzer import (
    _get_snippet,
    _parse_source,
    analyze,
    analyze_python_ast,
)
from app.services.code_assistant import _run_python_analyzer, run_bug_detection


def _pairs(issues: list[dict]) -> list[tuple[str, int]]:
    return [(issue["type"], issue["line"]) for issue in issues]


def test_empty_source_returns_no_issues():
    assert analyze_python_ast("") == []
    assert analyze("") == []


def test_analyze_raises_syntax_error_while_ast_returns_issue():
    bad = "def broken(:\n    pass\n"
    issues = analyze_python_ast(bad)
    assert len(issues) == 1
    assert issues[0]["type"] == "Syntax Error"
    assert issues[0]["severity"] == "error"
    assert issues[0]["line"] == 1
    assert "snippet" not in issues[0]
    assert "code_context" not in issues[0]

    try:
        analyze(bad)
    except SyntaxError:
        pass
    else:
        raise AssertionError("Expected analyze() to raise SyntaxError")


def test_fallback_skips_failing_chunk_and_keeps_valid_chunks(monkeypatch):
    real_parse = ast.parse

    def fail_on_bad_chunk(source, *args, **kwargs):
        if source.startswith("bad = 1\n"):
            raise ValueError("forced fallback")
        return real_parse(source, *args, **kwargs)

    monkeypatch.setattr(ast, "parse", fail_on_bad_chunk)
    code = "bad = 1\neval(x)\n"
    assert _pairs(analyze_python_ast(code)) == [("Eval Usage", 2)]


def test_tokenizer_failure_in_fallback_returns_empty(monkeypatch):
    def fail_parse(*args, **kwargs):
        raise ValueError("forced fallback")

    monkeypatch.setattr(ast, "parse", fail_parse)
    code = "x = 1\n'unterminated\n"
    assert _parse_source(code) == []
    assert analyze_python_ast(code) == []
    assert analyze(code) == []


def test_async_def_and_kw_only_mutable_defaults():
    code = "async def f(*, items=[]):\n    return items\n"
    assert _pairs(analyze_python_ast(code)) == [("Mutable Default Argument", 1)]


def test_multiple_mutable_defaults_reported_once_per_function():
    code = "def f(a=[], b={}, c={1, 2}):\n    return a, b, c\n"
    found = analyze_python_ast(code)
    issues = [i for i in found if i["type"] == "Mutable Default Argument"]
    assert len(issues) == 1
    assert issues[0]["line"] == 1


def test_call_expression_defaults_not_flagged():
    code = "def f(a=set(), b=list(), c=dict()):\n    return a, b, c\n"
    found = analyze_python_ast(code)
    assert not [i for i in found if i["type"] == "Mutable Default Argument"]


def test_attribute_eval_call_not_flagged():
    assert analyze_python_ast("builtins.eval(x)\n") == []


def test_bare_except_ignores_explicit_base_exception():
    code = "try:\n    pass\nexcept BaseException:\n    pass\n"
    assert analyze_python_ast(code) == []


def test_builtin_shadowing_multi_target_and_untracked_forms():
    assert _pairs(analyze_python_ast("list = dict = []\n")) == [
        ("Builtin Shadowing", 1),
        ("Builtin Shadowing", 1),
    ]
    untracked = (
        "list: int = 1\n"
        "(id := 2)\n"
        "for len in []:\n"
        "    pass\n"
        "def tuple():\n"
        "    pass\n"
    )
    found = analyze_python_ast(untracked)
    assert not [i for i in found if i["type"] == "Builtin Shadowing"]


def test_unused_import_star_and_dotted_submodule():
    assert analyze("from os import *\n") == []
    assert analyze("import os.path\nx = os.getcwd()\n") == []
    issues = analyze("import json as j\n")
    flagged = [i for i in issues if i["type"] == "Unused Import"]
    assert len(flagged) == 1
    assert "'j'" in flagged[0]["description"]


def test_unused_argument_skips_varargs_and_ignores_annotations():
    assert analyze("def f(*args, **kwargs):\n    return 1\n") == []
    issues = analyze("def f(x: int) -> int:\n    return 1\n")
    flagged = [i for i in issues if i["type"] == "Unused Argument"]
    assert len(flagged) == 1
    assert "'x'" in flagged[0]["description"]


def test_too_many_returns_counts_try_except_else_finally_and_async_def():
    try_code = (
        "def f():\n"
        "    try:\n"
        "        return 1\n"
        "    except Exception:\n"
        "        return 2\n"
        "    else:\n"
        "        return 3\n"
        "    finally:\n"
        "        return 4\n"
    )
    async_code = (
        "async def g(x):\n"
        "    if x == 1:\n"
        "        return 1\n"
        "    if x == 2:\n"
        "        return 2\n"
        "    if x == 3:\n"
        "        return 3\n"
        "    return 4\n"
    )
    for snippet in (try_code, async_code):
        hits = [i for i in analyze(snippet) if i["type"] == "Too Many Returns"]
        assert len(hits) == 1
        assert "4 return statements" in hits[0]["description"]


def test_deep_nesting_counts_elif_chain_and_skips_untracked_nodes():
    elif_code = (
        "def f(x):\n"
        "    if x == 1:\n"
        "        pass\n"
        "    elif x == 2:\n"
        "        pass\n"
        "    elif x == 3:\n"
        "        pass\n"
        "    elif x == 4:\n"
        "        pass\n"
    )
    hits = [i for i in analyze(elif_code) if i["type"] == "Deep Nesting"]
    assert [(i["line"], i["description"]) for i in hits] == [
        (8, "Nesting depth 4 exceeds the recommended maximum of 3.")
    ]

    async_code = (
        "async def g(a, b, c, d):\n"
        "    async for x in a:\n"
        "        async with b:\n"
        "            if c:\n"
        "                if d:\n"
        "                    return x\n"
    )
    assert not [i for i in analyze(async_code) if i["type"] == "Deep Nesting"]


def test_snippet_is_stripped_and_capped_at_120_chars():
    long_line = "    " + ("x" * 150) + "    \n"
    result = _get_snippet(long_line, 1)
    assert len(result) == 120
    assert result == "x" * 120
    assert _get_snippet(long_line, 0) == ""
    assert _get_snippet(long_line, 2) == ""


def test_metrics_failure_is_isolated_and_does_not_leak_details(monkeypatch, caplog):
    def broken_metrics_enabled():
        raise RuntimeError("SECRET_METRICS_ENDPOINT_TOKEN")

    monkeypatch.setattr(ast_analyzer, "metrics_enabled", broken_metrics_enabled)

    with caplog.at_level(logging.WARNING, logger="app.services.ast_analyzer"):
        issues = analyze_python_ast("eval('1')\n")

    assert _pairs(issues) == [("Eval Usage", 1)]
    assert any(
        "ast_analysis_metrics_failed entrypoint=analyze_python_ast "
        "error_type=RuntimeError" in rec.message
        for rec in caplog.records
    )
    assert "SECRET_METRICS_ENDPOINT_TOKEN" not in caplog.text


def test_metrics_failure_does_not_mask_syntax_error(monkeypatch, caplog):
    def broken_metrics_enabled():
        raise RuntimeError("metrics unavailable")

    monkeypatch.setattr(ast_analyzer, "metrics_enabled", broken_metrics_enabled)

    with caplog.at_level(logging.WARNING, logger="app.services.ast_analyzer"):
        with pytest.raises(SyntaxError):
            analyze("def broken(:\n    pass\n")

    assert any(
        "ast_analysis_metrics_failed entrypoint=analyze error_type=RuntimeError"
        in rec.message
        for rec in caplog.records
    )


def test_timeout_error_logs_safe_warning_and_reraises(monkeypatch, caplog):
    def slow_parse(*args, **kwargs):
        raise TimeoutError("SECRET_TIMEOUT_DETAIL")

    monkeypatch.setattr(ast, "parse", slow_parse)

    with caplog.at_level(logging.WARNING, logger="app.services.ast_analyzer"):
        with pytest.raises(TimeoutError):
            analyze_python_ast("SECRET_SOURCE_VALUE = 1\n")

    assert any(
        "ast_analysis_timeout entrypoint=analyze_python_ast "
        "error_type=TimeoutError" in rec.message
        and "source_chars=" in rec.message
        for rec in caplog.records
    )
    assert "SECRET_TIMEOUT_DETAIL" not in caplog.text
    assert "SECRET_SOURCE_VALUE" not in caplog.text


def test_unexpected_error_logs_safe_error_with_source_chars(monkeypatch, caplog):
    def explode(*args, **kwargs):
        raise RuntimeError("SECRET_INTERNAL_ERROR")

    monkeypatch.setattr(ast, "parse", explode)

    with caplog.at_level(logging.ERROR, logger="app.services.ast_analyzer"):
        with pytest.raises(RuntimeError):
            analyze("SECRET_SOURCE_VALUE = 1\n")

    assert any(
        "ast_analysis_failed entrypoint=analyze error_type=RuntimeError" in rec.message
        and "source_chars=" in rec.message
        for rec in caplog.records
    )
    assert "SECRET_INTERNAL_ERROR" not in caplog.text
    assert "SECRET_SOURCE_VALUE" not in caplog.text


def test_syntax_error_description_is_sanitized_and_line_clamped(monkeypatch):
    def weird_syntax_error(*args, **kwargs):
        exc = SyntaxError("line1\nSECRET_INTERNAL_TOKEN=" + ("x" * 200))
        exc.lineno = -3
        exc.text = "SECRET_SOURCE_LINE = 'abc'"
        raise exc

    monkeypatch.setattr(ast, "parse", weird_syntax_error)
    issues = analyze_python_ast("x = 1\n")
    assert len(issues) == 1
    assert issues[0]["type"] == "Syntax Error"
    assert issues[0]["line"] == 1
    assert issues[0]["description"] == "Python syntax error."
    assert "SECRET_INTERNAL_TOKEN" not in issues[0]["description"]
    assert "SECRET_SOURCE_LINE" not in issues[0]["description"]

    def empty_syntax_error(*args, **kwargs):
        exc = SyntaxError("")
        exc.lineno = None
        raise exc

    monkeypatch.setattr(ast, "parse", empty_syntax_error)
    issues = analyze_python_ast("x = 1\n")
    assert issues[0]["description"] == "Python syntax error."
    assert issues[0]["line"] == 1

    def allowlisted_syntax_error(*args, **kwargs):
        exc = SyntaxError("expected ':'")
        exc.lineno = 4
        raise exc

    monkeypatch.setattr(ast, "parse", allowlisted_syntax_error)
    issues = analyze_python_ast("def f()\n    pass\n")
    assert issues[0]["description"] == "Python syntax error: expected ':'."
    assert issues[0]["line"] == 4

    def indentation_error(*args, **kwargs):
        exc = IndentationError("custom SECRET_INDENT_DETAIL")
        exc.lineno = 2
        raise exc

    monkeypatch.setattr(ast, "parse", indentation_error)
    issues = analyze_python_ast("x = 1\n  y = 2\n")
    assert issues[0]["description"] == "Python syntax error: invalid indentation."
    assert "SECRET_INDENT_DETAIL" not in issues[0]["description"]

    def tab_error(*args, **kwargs):
        exc = TabError("custom SECRET_TAB_DETAIL")
        exc.lineno = 2
        raise exc

    monkeypatch.setattr(ast, "parse", tab_error)
    issues = analyze_python_ast("x = 1\n\ty = 2\n")
    assert (
        issues[0]["description"]
        == "Python syntax error: inconsistent use of tabs and spaces in indentation."
    )
    assert "SECRET_TAB_DETAIL" not in issues[0]["description"]


def test_real_cpython_syntax_error_does_not_leak_identifier_names():
    # CPython 3.12 embeds the offending token in SyntaxError.msg:
    # "f-string: invalid conversion character 'SECRET_API_KEY': ..."
    issues = analyze_python_ast("x = f'{a!SECRET_API_KEY}'\n")
    assert len(issues) == 1
    assert issues[0]["type"] == "Syntax Error"
    assert issues[0]["description"] == "Python syntax error."
    assert "SECRET_API_KEY" not in issues[0]["description"]


def test_caller_exception_logging_omits_message_and_traceback(monkeypatch, caplog):
    def broken(code):
        raise RuntimeError("SECRET_CALLER_INTERNAL_DETAIL")

    monkeypatch.setattr(code_assistant, "ast_analyze", broken)
    with caplog.at_level(logging.ERROR, logger="ai_assistant.api"):
        issues = run_bug_detection("value = eval(data)\n", "Python")

    assert "Eval Usage" in [issue["type"] for issue in issues]
    matching = [
        rec
        for rec in caplog.records
        if "python_ast_analysis_failed" in rec.message
        and "error_type=RuntimeError" in rec.message
    ]
    assert matching
    assert all(rec.exc_info is None for rec in matching)
    assert "SECRET_CALLER_INTERNAL_DETAIL" not in caplog.text


def test_caller_timeout_logging_is_safe_and_falls_back(caplog):
    def slow_analyzer(code):
        raise TimeoutError("SECRET_CALLER_TIMEOUT_DETAIL")

    with caplog.at_level(logging.WARNING, logger="ai_assistant.api"):
        result = _run_python_analyzer(slow_analyzer, "SECRET_SOURCE = 1\n")

    assert result == []
    matching = [
        rec
        for rec in caplog.records
        if "python_ast_analysis_timeout" in rec.message
        and "error_type=TimeoutError" in rec.message
    ]
    assert matching
    assert all(rec.exc_info is None for rec in matching)
    assert "SECRET_CALLER_TIMEOUT_DETAIL" not in caplog.text
    assert "SECRET_SOURCE" not in caplog.text


def test_tokenizer_recursion_error_degrades_safely(monkeypatch, caplog):
    def fail_parse(*args, **kwargs):
        raise ValueError("forced fallback")

    def fail_tokenize(*args, **kwargs):
        raise RecursionError("SECRET_TOKENIZER_STATE")

    monkeypatch.setattr(ast, "parse", fail_parse)
    monkeypatch.setattr(tokenize, "generate_tokens", fail_tokenize)

    with caplog.at_level(logging.WARNING, logger="app.services.ast_analyzer"):
        assert analyze_python_ast("SECRET_SOURCE = 1\n") == []

    assert any(
        "ast_tokenize_failed error_type=RecursionError" in rec.message
        and "source_chars=" in rec.message
        for rec in caplog.records
    )
    assert "SECRET_TOKENIZER_STATE" not in caplog.text
    assert "SECRET_SOURCE" not in caplog.text


def test_non_string_input_does_not_mask_original_error(monkeypatch, caplog):
    def fail_parse(source, *args, **kwargs):
        raise TypeError("expected string")

    monkeypatch.setattr(ast, "parse", fail_parse)

    with caplog.at_level(logging.ERROR, logger="app.services.ast_analyzer"):
        with pytest.raises(TypeError, match="expected string"):
            analyze_python_ast(None)  # type: ignore[arg-type]

    assert any(
        "ast_analysis_failed entrypoint=analyze_python_ast error_type=TypeError"
        in rec.message
        and "source_chars=0" in rec.message
        for rec in caplog.records
    )


def test_operation_metrics_failure_is_isolated_and_preserves_syntax_error(
    monkeypatch, caplog
):
    class _BrokenMetric:
        def labels(self, **kwargs):
            raise RuntimeError("SECRET_OP_METRIC_TOKEN")

    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setattr(
        ast_analyzer,
        "AST_ANALYZER_OPERATION_DURATION_SECONDS",
        _BrokenMetric(),
    )
    monkeypatch.setattr(
        ast_analyzer,
        "AST_ANALYZER_OPERATIONS_TOTAL",
        _BrokenMetric(),
    )

    with caplog.at_level(logging.WARNING, logger="app.services.ast_analyzer"):
        issues = analyze_python_ast("eval('1')\n")
        assert _pairs(issues) == [("Eval Usage", 1)]

        with pytest.raises(SyntaxError):
            analyze("def broken(:\n    pass\n")

    assert any(
        "ast_analysis_metrics_failed entrypoint=analyze_python_ast "
        "error_type=RuntimeError" in rec.message
        for rec in caplog.records
    )
    assert any(
        "ast_analysis_metrics_failed entrypoint=analyze error_type=RuntimeError"
        in rec.message
        for rec in caplog.records
    )
    assert "SECRET_OP_METRIC_TOKEN" not in caplog.text
