"""Regression tests for backend.app.services.line_utils."""

import code
from unittest import result

import pytest
from app.services.line_utils import (
    find_function_lines,
    find_lines_matching_pattern,
    find_undocumented_lines,
    format_code_snippet,
    get_line_content,
    get_lines_range,
    group_consecutive_lines,
    is_code_line,
)


class TestGetLineContent:
    def test_valid_one_based_lookup(self):
        code = "first\nsecond\n\nfourth"
        assert get_line_content(code, 1) == "first"
        assert get_line_content(code, 2) == "second"
        assert get_line_content(code, 3) == ""
        assert get_line_content(code, 4) == "fourth"

    def test_trailing_newline_does_not_create_extra_line(self):
        code = "first line\nsecond line\n"
        assert get_line_content(code, 1) == "first line"
        assert get_line_content(code, 2) == "second line"
        assert get_line_content(code, 3) == ""

    def test_out_of_range_and_empty_code(self):
        code = "only line"
        assert get_line_content(code, 0) == ""
        assert get_line_content(code, -3) == ""
        assert get_line_content(code, 2) == ""
        assert get_line_content("", 1) == ""


class TestGetLinesRange:
    def test_inclusive_range_and_boundary_clamping(self):
        code = "l1\nl2\nl3\nl4\nl5"
        assert get_lines_range(code, 2, 4) == ["l2", "l3", "l4"]
        assert get_lines_range(code, 0, 2) == ["l1", "l2"]
        assert get_lines_range(code, -5, 1) == ["l1"]
        assert get_lines_range(code, 4, 99) == ["l4", "l5"]

    def test_inverted_range_and_empty_code(self):
        assert get_lines_range("a\nb\nc", 3, 2) == []
        assert get_lines_range("", 1, 3) == []


class TestFormatCodeSnippet:

    def test_negative_context_lines(self):
        code = "line 1\nline 2\nline 3"

        result = format_code_snippet(code, line_numbers=[2], context_lines=-1)

        assert result == ""

    def test_highlights_target_lines_with_context(self):
        code = "\n".join(f"line_{i}" for i in range(1, 8))
        snippet = format_code_snippet(code, [4], context_lines=1)
        expected = "    3: line_3\n>>> 4: line_4\n    5: line_5\n"
        assert snippet == expected

    def test_clamps_context_at_file_boundaries(self):
        code = "a\nb\nc"
        snippet = format_code_snippet(code, [1], context_lines=5)
        expected = ">>> 1: a\n    2: b\n    3: c\n"
        assert snippet == expected

    def test_neutralizes_script_tags_case_insensitively(self):
        code = (
            "<script>alert(1)</script>\n"
            "<  ScRiPt type='text/javascript'>x</  SCRIPT >"
        )
        snippet = format_code_snippet(code, [1, 2], context_lines=0)
        assert "<script" not in snippet.lower()
        assert "</script" not in snippet.lower()
        assert "&lt;script>alert(1)&lt;/script&gt;" in snippet
        assert "&lt;script type='text/javascript'>x&lt;/script&gt;" in snippet

    def test_empty_line_numbers_renders_without_markers(self):
        code = "x = 1\ny = 2"
        snippet = format_code_snippet(code, [], context_lines=1)
        assert snippet == "    1: x = 1\n    2: y = 2\n"


class TestFindLinesMatchingPattern:

    def test_invalid_regex_raises_error(self):
        import re

        with pytest.raises(re.error):
            find_lines_matching_pattern("hello world", "[")

    def test_case_insensitive_regex_matches(self):
        code = "TODO: fix\nnormal line\ntodo: refactor\nFIXME: edge case"
        assert find_lines_matching_pattern(code, r"todo:") == [1, 3]
        assert find_lines_matching_pattern(code, r"fixme") == [4]

    def test_no_matches_or_empty_code(self):
        assert find_lines_matching_pattern("alpha\nbeta", r"gamma") == []
        assert find_lines_matching_pattern("", r".+") == []


class TestGroupConsecutiveLines:
    def test_empty_and_single_element(self):
        assert group_consecutive_lines([]) == []
        assert group_consecutive_lines([7]) == [(7, 7)]

    def test_sorts_deduplicates_and_groups_ranges(self):
        assert group_consecutive_lines([5, 1, 2, 2, 3, 10, 11, 8]) == [
            (1, 3),
            (5, 5),
            (8, 8),
            (10, 11),
        ]


class TestFindFunctionLines:

    def test_javascript_named_function_name(self):
        code = """function calculateTotal() {
       return 100;
    }"""

        result = find_function_lines(code, "JavaScript")

        assert len(result) == 1
        assert result[0]["name"] == "calculateTotal"
        assert result[0]["start_line"] == 1

    def test_python_functions(self):
        code = "def alpha(x):\n    return x + 1\n\ndef beta():\n    return 42\n"
        funcs = find_function_lines(code, "Python")
        assert funcs == [
            {"name": "alpha", "start_line": 1, "end_line": 3, "length": 3},
            {"name": "beta", "start_line": 4, "end_line": 5, "length": 2},
        ]

    def test_empty_source_code(self):
        assert find_function_lines("", "Python") == []
        assert find_function_lines("", "JavaScript") == []
        assert find_function_lines("", "Java") == []

    def test_javascript_and_typescript_functions(self):
        code = (
            "function greet(name) {\n"
            "  return name;\n"
            "}\n"
            "const cb = () => {\n"
            "  return 1;\n"
            "};\n"
        )
        for lang in ("JavaScript", "TypeScript"):
            funcs = find_function_lines(code, lang)
            assert [f["name"] for f in funcs] == ["greet", "anonymous"]
            assert funcs[0]["start_line"] == 1
            assert funcs[1]["start_line"] == 4

    def test_java_and_unsupported_languages(self):
        java_code = "public static void main(String[] args) {\n    return;\n}\n"
        java_funcs = find_function_lines(java_code, "Java")
        assert len(java_funcs) == 1
        assert java_funcs[0]["start_line"] == 1
        assert java_funcs[0]["end_line"] == 3
        assert find_function_lines("fn main() {}", "Rust") == []


class TestFindUndocumentedLines:
    def test_comment_proximity_window_and_skips(self):
        code = (
            "# Header comment\n"
            "x = 1\n"
            "y = 2\n"
            "z = 3\n"
            "\n"
            "// JS style comment\n"
            "a = 10\n"
        )
        # Line 2 (offset -1) and line 3 (offset -2) are within 2 lines of line 1;
        # line 4 is 3 lines away so it is undocumented.
        assert find_undocumented_lines(code) == [4]

    def test_skips_blank_and_docstring_delimiter_lines(self):
        code = '"""Docstring"""\n\n* bullet\nvalue = 42\n'
        assert find_undocumented_lines(code) == [4]

    @pytest.mark.parametrize(
        "language, line",
        [
            ("Python", "total = 1  # running total"),
            ("Python", "url = 'http://a.b/#c'  # link"),
            ("JavaScript", "let a = 1; // first"),
            ("JavaScript", "let b = /\\//; // a slash"),
            ("TypeScript", "let c = `#${d}`; /* colour */"),
            ("Java", "int i = 0; // index"),
            ("PHP", "$a = 1; # one"),
        ],
    )
    def test_trailing_comment_documents_its_own_line_only(self, language, line):
        assert find_undocumented_lines(f"{line}\nnext_line()", language) == [2]

    @pytest.mark.parametrize(
        "language, code",
        [
            ("Python", "color = '#fff'"),
            ("Python", 'text = "it\\"s # not a comment"'),
            ("Python", "half = 7 // 2"),
            ("JavaScript", 'const url = "https://example.com";'),
            ("JavaScript", "const url = `https://example.com/*`;"),
            ("JavaScript", "const re = /https?:\\/\\//;"),
            ("JavaScript", "this.#count = 1;"),
        ],
    )
    def test_comment_marker_that_is_not_a_comment(self, language, code):
        assert find_undocumented_lines(code, language) == [1]

    def test_comment_marker_inside_multiline_string(self):
        code = 'text = """\nvalue # still text\n"""\nx = 1  # comment\n'
        assert 2 in find_undocumented_lines(code)
        assert 4 not in find_undocumented_lines(code)

    def test_code_after_block_comment_is_checked_again(self):
        code = "run(); /* starts here\nends here */ stop();\nlet a = 1;"
        assert find_undocumented_lines(code, "JavaScript") == [2, 3]


class TestIsCodeLine:
    def test_identifies_code_vs_non_code_lines(self):
        assert is_code_line("x = 1")
        assert is_code_line("    return True")
        assert not is_code_line("")
        assert not is_code_line("   \t  ")
        assert not is_code_line("# python comment")
        assert not is_code_line("  // js comment")
        assert not is_code_line("/* block comment")
        assert not is_code_line(" * doc line")
        assert not is_code_line('"""docstring"""')
        assert not is_code_line("'''docstring'''")


def test_python_function_with_return_annotation():
    code = "def add(a: int, b: int) -> int:\n    return a + b\n"

    assert find_function_lines(code, "Python") == [
        {"name": "add", "start_line": 1, "end_line": 2, "length": 2}
    ]


def test_python_function_with_multiline_return_annotation():
    code = (
        "def get_values() -> tuple[\n"
        "    int,\n"
        "    str\n"
        "]:\n"
        "    return 1, 'hello'\n"
    )

    assert find_function_lines(code, "Python") == [
        {"name": "get_values", "start_line": 1, "end_line": 5, "length": 5}
    ]


@pytest.mark.parametrize("start, end", [(1, -1), (1, 0), (-5, -2), (3, 2)])
def test_get_lines_range_returns_empty_for_invalid_range(start, end):
    assert get_lines_range("a\nb\nc\nd", start, end) == []
