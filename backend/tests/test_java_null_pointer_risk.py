"""Regression tests for the Java ``Null Pointer Risk`` rule."""

import pytest
from app.services.code_assistant import run_bug_detection

RULE = "Null Pointer Risk"


def _lines(code: str) -> list[int]:
    return [i["line"] for i in run_bug_detection(code, "Java") if i["type"] == RULE]


@pytest.mark.parametrize(
    "code",
    [
        'System.out.println("hi");',
        "int m = Math.max(a, b);",
        "boolean same = java.util.Objects.equals(a, b);",
        "this.save();",
        "super.close();",
        'boolean ok = "yes".equals(answer);',
        "// call user.getName() here",
        'String s = "user.getName()";',
        "run();",
    ],
)
def test_calls_that_cannot_hit_null_are_not_reported(code: str):
    assert _lines(code) == []


@pytest.mark.parametrize(
    "code",
    [
        "user.getName();",
        "this.user.getName();",
        "order.customer.getName();",
        "System.out.println(user.getName());",
        "int m = Math.max(a.size(), b);",
        "user . getName ();",
    ],
)
def test_calls_on_variables_are_still_reported(code: str):
    assert _lines(code) == [1]


def test_reports_each_line_once():
    code = "a.run(); b.run();\nMath.abs(1);\nc.run();"
    assert _lines(code) == [1, 3]
