"""Tests for the AST-based Python analyzer."""

import pytest
from app.services.ast_analyzer import MAX_SOURCE_CHARS, analyze, analyze_python_ast


def _types(code: str) -> list[str]:
    return [i["type"] for i in analyze_python_ast(code)]


# ── Mutable Default Arguments ─────────────────────────────────────────────────


def test_mutable_default_list():
    issues = _types("def f(x=[]): pass")
    assert "Mutable Default Argument" in issues


def test_mutable_default_dict():
    issues = _types("def f(x={}): pass")
    assert "Mutable Default Argument" in issues


def test_mutable_default_set():
    issues = _types("def f(x=set()): pass\ndef g(y={1, 2}): pass")
    assert "Mutable Default Argument" in issues


def test_no_mutable_default_with_none():
    issues = _types("def f(x=None): pass")
    assert "Mutable Default Argument" not in issues


def test_no_mutable_default_immutable():
    issues = _types("def f(x=0, y='hello', z=True): pass")
    assert "Mutable Default Argument" not in issues


# ── Bare Except ───────────────────────────────────────────────────────────────


def test_bare_except_detected():
    code = "try:\n    pass\nexcept:\n    pass"
    assert "Bare Except" in _types(code)


def test_bare_except_line_number():
    code = "try:\n    pass\nexcept:\n    pass"
    issues = analyze_python_ast(code)
    bare = next(i for i in issues if i["type"] == "Bare Except")
    assert bare["line"] == 3


def test_specific_except_not_flagged():
    code = "try:\n    pass\nexcept ValueError:\n    pass"
    assert "Bare Except" not in _types(code)


def test_except_exception_not_flagged():
    code = "try:\n    pass\nexcept Exception as e:\n    pass"
    assert "Bare Except" not in _types(code)


# ── Eval / Exec Usage ─────────────────────────────────────────────────────────


def test_eval_detected():
    assert "Eval Usage" in _types("x = eval(user_input)")


def test_exec_detected():
    assert "Exec Usage" in _types("exec(code_string)")


def test_eval_line_number():
    code = "x = 1\ny = eval('1+2')"
    issues = analyze_python_ast(code)
    ev = next(i for i in issues if i["type"] == "Eval Usage")
    assert ev["line"] == 2


def test_eval_severity_is_error():
    issues = analyze_python_ast("eval('x')")
    ev = next(i for i in issues if i["type"] == "Eval Usage")
    assert ev["severity"] == "error"


def test_no_false_positive_ast_literal_eval():
    # ast.literal_eval is safe — should not be flagged
    issues = _types("import ast\nast.literal_eval('1')")
    assert "Eval Usage" not in issues


# ── Builtin Shadowing ─────────────────────────────────────────────────────────


def test_shadow_list():
    assert "Builtin Shadowing" in _types("list = []")


def test_shadow_id():
    assert "Builtin Shadowing" in _types("id = 1")


def test_shadow_len():
    assert "Builtin Shadowing" in _types("len = lambda x: 0")


def test_shadow_print():
    assert "Builtin Shadowing" in _types("print = None")


def test_no_shadow_for_user_names():
    assert "Builtin Shadowing" not in _types("result = 42\nmy_list = []")


# ── Unreachable Code ──────────────────────────────────────────────────────────


def test_unreachable_after_return():
    code = "def f():\n    return 1\n    print('dead')"
    assert "Unreachable Code" in _types(code)


def test_unreachable_after_raise():
    code = "def f():\n    raise ValueError()\n    x = 1"
    assert "Unreachable Code" in _types(code)


def test_reachable_code_not_flagged():
    code = "def f():\n    x = 1\n    return x"
    assert "Unreachable Code" not in _types(code)


def test_unreachable_line_number():
    code = "def f():\n    return 1\n    print('dead')"
    issues = analyze_python_ast(code)
    dead = next(i for i in issues if i["type"] == "Unreachable Code")
    assert dead["line"] == 3


# ── Syntax Errors ─────────────────────────────────────────────────────────────


def test_syntax_error_returns_issue():
    issues = analyze_python_ast("def f(:\n    pass")
    assert len(issues) == 1
    assert issues[0]["type"] == "Syntax Error"


def test_syntax_error_severity():
    issues = analyze_python_ast("def f(:\n    pass")
    assert issues[0]["severity"] == "error"


def test_syntax_error_does_not_crash():
    result = analyze_python_ast("!!!invalid python@@@")
    assert isinstance(result, list)
    assert result[0]["type"] == "Syntax Error"


# ── Clean Code ────────────────────────────────────────────────────────────────


def test_clean_code_returns_no_ast_issues():
    code = """
def add(a: int, b: int) -> int:
    return a + b
"""
    assert analyze_python_ast(code) == []


def test_issue_shape_has_required_fields():
    issues = analyze_python_ast("eval('x')")
    for issue in issues:
        assert "type" in issue
        assert "description" in issue
        assert "suggestion" in issue
        assert "severity" in issue
        assert "line" in issue
        assert issue["severity"] in ("error", "warning", "info")


def test_unreachable_code():
    code = "def f():\n    return 1\n    x = 2\n"
    issues = analyze(code)
    assert any(i["type"] == "Unreachable Code" for i in issues)


def test_unused_import():
    code = "import os\nx = 1\n"
    issues = analyze(code)
    assert any(i["type"] == "Unused Import" for i in issues)


def test_unused_argument():
    code = "def f(x, y):\n    return x\n"
    issues = analyze(code)
    assert any("y" in i["description"] for i in issues)


def test_clean_code_no_false_positives():
    code = "import os\ndef f(x):\n    return os.path.join(x)\n"
    issues = analyze(code)
    assert issues == []


def test_correct_line_number_unreachable():
    code = "def f():\n    return 1\n    x = 2\n"
    issues = analyze(code)
    unreachable = [i for i in issues if i["type"] == "Unreachable Code"]
    assert unreachable[0]["line"] == 3  # x = 2 is on line 3


def test_self_not_flagged_as_unused():
    code = "class A:\n    def f(self):\n        pass\n"
    issues = analyze(code)
    assert not any("self" in i["description"] for i in issues)


def test_underscore_param_not_flagged():
    code = "def f(x, _ignored):\n    return x\n"
    issues = analyze(code)
    assert not any("_ignored" in i["description"] for i in issues)


def test_used_alias_not_flagged():
    code = "import os as o\npath = o.getcwd()\n"
    issues = analyze(code)
    assert not any(i["type"] == "Unused Import" for i in issues)


def test_too_many_returns_exact_boundary():
    # 3 returns = should NOT flag
    code = "def f(x):\n    if x==1: return 1\n    if x==2: return 2\n    return 3\n"
    issues = analyze(code)
    assert not any(i["type"] == "Too Many Returns" for i in issues)


def test_unreachable_only_flags_after_not_before():
    # code BEFORE return should not be flagged
    code = "def f():\n    x = 2\n    return x\n"
    issues = analyze(code)
    assert not any(i["type"] == "Unreachable Code" for i in issues)


def test_nested_function_returns_not_counted_in_outer():
    # inner function has 4 returns, outer has 1 — outer should NOT be flagged
    code = (
        "def outer():\n"
        "    def inner(x):\n"
        "        if x==1: return 1\n"
        "        if x==2: return 2\n"
        "        if x==3: return 3\n"
        "        return 4\n"
        "    return inner\n"
    )
    issues = analyze(code)
    flagged = [i for i in issues if i["type"] == "Too Many Returns"]
    assert all("inner" in i["description"] for i in flagged)  # only inner flagged


def test_deep_nesting_exact_boundary():
    # exactly 3 levels deep — should NOT flag
    code = (
        "def f():\n"
        "    for a in x:\n"
        "        for b in y:\n"
        "            if True:\n"
        "                pass\n"
    )
    issues = analyze(code)
    assert not any(i["type"] == "Deep Nesting" for i in issues)


def test_too_many_returns_triggered():
    code = (
        "def f():\n"
        "    if True: return 1\n"
        "    if True: return 2\n"
        "    if True: return 3\n"
        "    return 4\n"
    )
    issues = analyze(code)
    assert any(i["type"] == "Too Many Returns" for i in issues)


def test_deep_nesting():
    code = (
        "def f():\n"
        "    while True:\n"
        "        for i in range(10):\n"
        "            for j in range(5):\n"
        "                if True:\n"
        "                    return 1\n"
    )
    issues = analyze(code)
    assert any(i["type"] == "Deep Nesting" for i in issues)


def test_used_argument_not_flagged():
    code = "def f(x):\n    return x"
    issues = analyze(code)
    assert not any(i["type"] == "Unused Argument" for i in issues)


def test_used_import_not_flagged():
    code = "import math\nx = math.sqrt(16)\n"
    issues = analyze(code)
    assert not any(i["type"] == "Unused Import" for i in issues)


# ── Unreachable code: shared logic between analyze_python_ast and analyze ─────


def _unreachable_lines(issues) -> set:
    return {i["line"] for i in issues if i["type"] == "Unreachable Code"}


_UNREACHABLE_SNIPPET = (
    "def f(x):\n"
    "    for i in x:\n"
    "        if i:\n"
    "            return 1\n"
    "            a = 1\n"
    "            b = 2\n"
    "        break\n"
    "        c = 3\n"
    "    raise ValueError\n"
    "    d = 4\n"
)


def test_unreachable_after_break_and_continue_in_loop():
    code = "for i in range(3):\n    break\n    x = 1\nfor j in range(3):\n    continue\n    y = 2\n"
    assert _unreachable_lines(analyze_python_ast(code)) == {3, 6}


def test_unreachable_after_nested_return_in_if():
    code = "def f(x):\n    if x:\n        return 1\n        y = 2\n    return 3\n"
    assert _unreachable_lines(analyze_python_ast(code)) == {4}


def test_ast_and_analyze_agree_on_unreachable_lines():
    from app.services.code_assistant import run_bug_detection

    expected = {5, 6, 8, 10}
    assert _unreachable_lines(analyze_python_ast(_UNREACHABLE_SNIPPET)) == expected
    assert _unreachable_lines(analyze(_UNREACHABLE_SNIPPET)) == expected
    assert (
        _unreachable_lines(run_bug_detection(_UNREACHABLE_SNIPPET, "Python"))
        == expected
    )


def test_issue_shape_snippet_only_from_analyze():
    ast_issues = analyze_python_ast(_UNREACHABLE_SNIPPET)
    assert ast_issues
    assert all("snippet" not in i and "code_context" not in i for i in ast_issues)
    full = [i for i in analyze(_UNREACHABLE_SNIPPET) if i["type"] == "Unreachable Code"]
    assert full and all(i["snippet"] and i["code_context"] == "" for i in full)


# ── Input validation ──────────────────────────────────────────────────────────

_NON_STRING_INPUTS = [
    None,
    42,
    3.14,
    True,
    b"eval(x)",
    bytearray(b"x=1"),
    ["x=1"],
    {"x": 1},
    object(),
]


@pytest.mark.parametrize("value", _NON_STRING_INPUTS)
def test_analyze_rejects_non_string_input(value):
    with pytest.raises(TypeError, match="source must be str"):
        analyze(value)


@pytest.mark.parametrize("value", _NON_STRING_INPUTS)
def test_analyze_python_ast_rejects_non_string_input(value):
    with pytest.raises(TypeError, match="source must be str"):
        analyze_python_ast(value)


@pytest.mark.parametrize("code", ["", "   \n\t"])
def test_empty_and_whitespace_return_no_issues(code):
    assert analyze_python_ast(code) == []
    assert analyze(code) == []


def test_max_size_boundary():
    code = "x = 1\n"
    padding = "#" * (MAX_SOURCE_CHARS - len(code) - 1)
    at_limit = code + padding + "\n"
    assert len(at_limit) == MAX_SOURCE_CHARS
    assert analyze_python_ast(at_limit) == []
    assert analyze(at_limit) == []

    over_limit = at_limit + "#"
    assert len(over_limit) == MAX_SOURCE_CHARS + 1
    issues = analyze_python_ast(over_limit)
    assert len(issues) == 1
    assert issues[0]["type"] == "Invalid Input"
    assert issues[0]["severity"] == "error"
    assert issues[0]["line"] == 1
    with pytest.raises(ValueError, match="character limit"):
        analyze(over_limit)


def test_null_bytes_are_stripped_and_findings_survive():
    ast_issues = analyze_python_ast("x = 1\n\x00y = eval('1')\n")
    assert [(i["type"], i["line"]) for i in ast_issues] == [("Eval Usage", 2)]
    full_issues = analyze("import os\n\x00x = 1\n")
    assert [(i["type"], i["line"]) for i in full_issues] == [("Unused Import", 1)]


def test_leading_bom_is_stripped():
    ast_issues = analyze_python_ast("\ufefflist = []\n")
    assert [(i["type"], i["line"]) for i in ast_issues] == [("Builtin Shadowing", 1)]
    full_issues = analyze("\ufeffimport os\n")
    assert [(i["type"], i["line"]) for i in full_issues] == [("Unused Import", 1)]


def test_surrogate_input_is_invalid_input():
    code = 'x = "\ud800"'
    issues = analyze_python_ast(code)
    assert len(issues) == 1
    assert issues[0]["type"] == "Invalid Input"
    assert issues[0]["severity"] == "error"
    assert issues[0]["line"] == 1
    with pytest.raises(ValueError) as exc_info:
        analyze(code)
    assert not isinstance(exc_info.value, UnicodeEncodeError)


def test_analyze_still_raises_syntax_error():
    with pytest.raises(SyntaxError):
        analyze("def f(:\n pass")
