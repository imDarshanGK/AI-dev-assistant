"""Regression tests for rules that must ignore comments and strings."""

import pytest
from app.services.code_assistant import _blank_comments_and_strings, run_bug_detection

EQUALITY = "== Instead of ==="
LEAK = "Memory Leak"


def _lines(code: str, language: str, rule: str) -> list[int]:
    return [i["line"] for i in run_bug_detection(code, language) if i["type"] == rule]


@pytest.mark.parametrize("language", ["JavaScript", "TypeScript"])
@pytest.mark.parametrize(
    "code",
    [
        "// true when a == b",
        "/* compare\n   a == b\n*/",
        "const s = 'a == b';",
        'const s = "a != b";',
        "const s = `a == b`;",
        "if (a === b) {}",
    ],
)
def test_equality_rule_ignores_comments_and_strings(code: str, language: str):
    assert _lines(code, language, EQUALITY) == []


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("if (a == b) {}", [1]),
        ("if (a != b) {} // loose", [1]),
        ('if (a == "x") {}', [1]),
        ("const u = 'https://x.dev'; if (a == b) {}", [1]),
        ("/* one\n two */\nif (a == b) {}", [3]),
        ("const s = `${a == b}`;", [1]),
        ("t.replace(/'/g, '');\nif (a == b) {}", [2]),
    ],
)
def test_equality_rule_still_reports_code(code: str, expected: list[int]):
    assert _lines(code, "JavaScript", EQUALITY) == expected


@pytest.mark.parametrize(
    "code",
    [
        "// create a new object",
        "/* a new\n   new buffer */",
        'std::string s = "new user";',
        "int* p = new int(5); delete p;",
    ],
)
def test_memory_leak_rule_ignores_comments_and_strings(code: str):
    assert _lines(code, "C++", LEAK) == []


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("int* p = new int(5);", [1]),
        ("int* p = new int(5); // delete later", [1]),
        ("int n = 1'000; int* p = new int(n); char c = 'x';", [1]),
    ],
)
def test_memory_leak_rule_still_reports_code(code: str, expected: list[int]):
    assert _lines(code, "C++", LEAK) == expected


def test_blanking_keeps_positions():
    code = "a = 'x\\'y'; // note\n/* b\n c */ d = `p ${q} r`;"
    blanked = _blank_comments_and_strings(code)
    assert len(blanked) == len(code)
    assert blanked.count("\n") == code.count("\n")
    assert blanked.split() == ["a", "=", ";", "d", "=", "${q}", ";"]


def test_snippet_shows_the_original_line():
    issues = run_bug_detection('if (a == "x") {}', "JavaScript")
    snippets = [i["code_snippet"] for i in issues if i["type"] == EQUALITY]
    assert snippets == ['if (a == "x") {}']
