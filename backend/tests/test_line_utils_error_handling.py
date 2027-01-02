"""Error-handling and input-guard tests for backend.app.services.line_utils."""

from __future__ import annotations

import logging
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.services import line_utils  # noqa: E402


@pytest.mark.parametrize("bad_code", [None, 123, b"bytes"])
def test_non_string_code_raises_value_error_safely(bad_code, caplog):
    with caplog.at_level(logging.WARNING, logger="app.services.line_utils"):
        with pytest.raises(ValueError, match="code must be a string"):
            line_utils.get_line_content(bad_code, 1)
        with pytest.raises(ValueError, match="code must be a string"):
            line_utils.get_lines_range(bad_code, 1, 2)
        with pytest.raises(ValueError, match="code must be a string"):
            line_utils.format_code_snippet(bad_code, [1])
        with pytest.raises(ValueError, match="code must be a string"):
            line_utils.find_lines_matching_pattern(bad_code, "x")
        with pytest.raises(ValueError, match="code must be a string"):
            line_utils.find_function_lines(bad_code, "Python")
        with pytest.raises(ValueError, match="code must be a string"):
            line_utils.find_undocumented_lines(bad_code)

    assert any(
        "line_utils_invalid_input param=code" in r.message for r in caplog.records
    )


@pytest.mark.parametrize("bad_line_num", [None, "1", True, 1.5])
def test_non_int_indices_raise_value_error(bad_line_num):
    with pytest.raises(ValueError, match="must be an integer"):
        line_utils.get_line_content("a\nb", bad_line_num)
    with pytest.raises(ValueError, match="must be an integer"):
        line_utils.get_lines_range("a\nb", bad_line_num, 2)
    with pytest.raises(ValueError, match="must be an integer"):
        line_utils.get_lines_range("a\nb", 1, bad_line_num)
    with pytest.raises(ValueError, match="must be an integer"):
        line_utils.format_code_snippet("a\nb", [1], context_lines=bad_line_num)


@pytest.mark.parametrize("bad_numbers", [None, "12", 42, [1, True], ["1"]])
def test_invalid_line_number_collections_raise_value_error(bad_numbers):
    with pytest.raises(ValueError):
        line_utils.format_code_snippet("a\nb", bad_numbers)
    with pytest.raises(ValueError):
        line_utils.group_consecutive_lines(bad_numbers)


def test_find_lines_matching_pattern_logs_invalid_regex_without_code_leak(caplog):
    secret_code = "SECRET_SOURCE_LINE = 'token123'"
    with caplog.at_level(logging.WARNING, logger="app.services.line_utils"):
        with pytest.raises(re.error):
            line_utils.find_lines_matching_pattern(secret_code, "[unclosed")

    assert any(
        "line_utils_invalid_regex error_type=" in r.message for r in caplog.records
    )
    assert "SECRET_SOURCE_LINE" not in caplog.text

    with pytest.raises(ValueError, match="pattern must be a string"):
        line_utils.find_lines_matching_pattern("x = 1", None)


def test_find_function_lines_rejects_non_string_language():
    with pytest.raises(ValueError, match="language must be a string"):
        line_utils.find_function_lines("def f():\n    pass\n", None)


def test_is_code_line_returns_strict_bool_and_rejects_non_string():
    empty_res = line_utils.is_code_line("")
    ws_res = line_utils.is_code_line("   \t ")
    comment_res = line_utils.is_code_line("  # comment")
    code_res = line_utils.is_code_line("x = 1")

    assert empty_res is False
    assert ws_res is False
    assert comment_res is False
    assert code_res is True

    with pytest.raises(ValueError, match="line must be a string"):
        line_utils.is_code_line(None)
