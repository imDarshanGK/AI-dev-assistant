"""Regression tests for the ``Promise Not Awaited`` rule."""

import time

import pytest
from app.services.code_assistant import run_bug_detection

RULE = "Promise Not Awaited"


def _lines(code: str, language: str = "JavaScript") -> list[int]:
    return [i["line"] for i in run_bug_detection(code, language) if i["type"] == RULE]


@pytest.mark.parametrize(
    "code",
    [
        "fetch(url).then(r => r.json()).catch(handleError);",
        "fetch(url)\n  .then(r => r.json())\n  .catch(handleError);",
        "fetch(url).catch(handleError).finally(done);",
        "window.fetch(url).catch(handleError);",
        "const res = await fetch(url);",
        "const res = await window.fetch(url);",
        "const res = await (fetch(url));",
        "const data = await fetch(url).then(r => r.json());",
        "function load() { return fetch(url); }",
        "const load = () => fetch(url);",
        "function wait() { return new Promise(resolve => run(resolve)); }",
        "const [a, b] = await Promise.all([fetch(x), fetch(y)]);",
        "Promise.all([fetch(x), fetch(y)]).catch(handleError);",
        "return new Loader(fetch(url));",
        "// fetch(url)",
        "const label = 'fetch(url)';",
    ],
)
def test_handled_promise_is_not_reported(code: str):
    assert _lines(code) == []


@pytest.mark.parametrize(
    "code",
    [
        "fetch(url);",
        "window.fetch(url);",
        "fetch(url).then(r => r.json());",
        "new Promise(resolve => run(resolve));",
        "Promise.all([fetch(x), fetch(y)]);",
        "const pending = fetch(url);",
        "items.forEach(item => { fetch(item); });",
        "async function f() { await run(() => { fetch(url); }); }",
        "fetch(url",
    ],
)
def test_unhandled_promise_is_still_reported(code: str):
    assert _lines(code) == [1]


def test_catch_on_another_statement_does_not_count():
    assert _lines("fetch(a);\nfetch(b).catch(handleError);") == [1]


def test_inner_catch_does_not_cover_the_outer_promise():
    assert _lines("fetch(a).then(() => { load().catch(handleError); });") == [1]


def test_quote_in_regex_literal_does_not_hide_later_lines():
    assert _lines("const s = t.replace(/'/g, '');\nfetch(url);") == [2]


def test_typescript_is_covered():
    assert (
        _lines("const load = (): Promise<Response> => fetch(url);", "TypeScript") == []
    )
    assert _lines("fetch(url);", "TypeScript") == [1]


def test_deeply_nested_calls_stay_fast():
    started = time.perf_counter()
    assert _lines("fetch(" * 5000 + ")" * 5000) == [1]
    assert _lines("fetch(url)" + ".fetch(url)" * 5000) == [1]
    assert time.perf_counter() - started < 5
