"""Input validation tests for backend/app/services/ast_analyzer.py."""

from __future__ import annotations

import ast
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.services import ast_analyzer  # noqa: E402


@pytest.mark.parametrize("bad_input", [None, 123, b"x = 1", ["x = 1"], {}])
def test_non_string_code_raises_value_error(bad_input):
    with pytest.raises(ValueError, match="code must be a string"):
        ast_analyzer.analyze_python_ast(bad_input)

    with pytest.raises(ValueError, match="source must be a string"):
        ast_analyzer.analyze(bad_input)

    with pytest.raises(ValueError, match="source must be a string"):
        ast_analyzer._parse_source(bad_input)

    with pytest.raises(ValueError, match="source must be a string"):
        ast_analyzer._split_top_level_statements(bad_input)


def test_get_snippet_validates_code_and_line():
    with pytest.raises(ValueError, match="code must be a string"):
        ast_analyzer._get_snippet(None, 1)

    for bad_line in (None, "1", True, 1.5):
        with pytest.raises(ValueError, match="line must be an integer"):
            ast_analyzer._get_snippet("x = 1\n", bad_line)

    assert ast_analyzer._get_snippet("x = 1\n", 1) == "x = 1"
    assert ast_analyzer._get_snippet("x = 1\n", 0) == ""


@pytest.mark.parametrize(
    "detector",
    [
        ast_analyzer.detect_unreachable_code,
        ast_analyzer.detect_unused_imports,
        ast_analyzer.detect_unused_arguments,
        ast_analyzer.detect_too_many_returns,
        ast_analyzer.detect_deep_nesting,
    ],
)
def test_detectors_validate_tree_and_code_types(detector):
    with pytest.raises(ValueError, match="tree must be an ast.AST node"):
        detector("not-an-ast", "x = 1\n")

    valid_tree = ast.parse("x = 1\n")
    with pytest.raises(ValueError, match="code must be a string"):
        detector(valid_tree, b"x = 1\n")


def test_run_ast_entrypoint_validates_entrypoint_name():
    for bad_entrypoint in (None, 123, "", "   "):
        with pytest.raises(ValueError, match="entrypoint must be a non-empty string"):
            ast_analyzer._run_ast_entrypoint(
                bad_entrypoint,
                "x = 1\n",
                lambda _trees: [],
                handle_syntax_error=False,
            )


def test_empty_and_whitespace_strings_remain_valid():
    assert ast_analyzer.analyze_python_ast("") == []
    assert ast_analyzer.analyze_python_ast("   \n\t ") == []
    assert ast_analyzer.analyze("") == []
    assert ast_analyzer.analyze("   \n\t ") == []
