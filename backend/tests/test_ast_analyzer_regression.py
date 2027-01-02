"""Regression tests for AST analyzer contracts and edge cases."""

import ast

from app.services.ast_analyzer import (
    _get_snippet,
    _parse_source,
    analyze,
    analyze_python_ast,
)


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
