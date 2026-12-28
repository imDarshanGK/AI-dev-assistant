"""Tests for AST analyzer observability metrics and structured logging."""

from __future__ import annotations

import ast
import logging
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import main as app_main  # noqa: E402
from app.observability import (  # noqa: E402
    AST_ANALYSES_TOTAL,
    AST_ANALYSIS_DURATION_SECONDS,
)
from app.services import ast_analyzer  # noqa: E402

client = TestClient(app_main.app, raise_server_exceptions=False)


def _counter_value(entrypoint: str, outcome: str) -> float:
    return AST_ANALYSES_TOTAL.labels(
        entrypoint=entrypoint,
        outcome=outcome,
    )._value.get()


def _duration_count(entrypoint: str) -> float:
    for metric in AST_ANALYSIS_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name == "qyverixai_ast_analysis_duration_seconds_count"
                and sample.labels.get("entrypoint") == entrypoint
            ):
                return sample.value
    return 0.0


def test_ast_analyzer_success_records_metrics_and_safe_logs(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_ast = _counter_value("analyze_python_ast", "success")
    before_analyze = _counter_value("analyze", "success")
    before_duration = _duration_count("analyze_python_ast")

    secret_code = "SECRET_AST_VAR = 1\ndef f():\n    eval('1 + 1')\n"
    with caplog.at_level(logging.DEBUG, logger="app.services.ast_analyzer"):
        ast_issues = ast_analyzer.analyze_python_ast(secret_code)
        func_issues = ast_analyzer.analyze("def g(unused):\n    return 1\n")

    assert any(i["type"] == "Eval Usage" for i in ast_issues)
    assert any(i["type"] == "Unused Argument" for i in func_issues)
    assert _counter_value("analyze_python_ast", "success") == before_ast + 1
    assert _counter_value("analyze", "success") == before_analyze + 1
    assert _duration_count("analyze_python_ast") == before_duration + 1

    ast_logs = [
        rec for rec in caplog.records if rec.name == "app.services.ast_analyzer"
    ]
    assert any(
        "ast_analysis_completed entrypoint=analyze_python_ast outcome=success"
        in rec.message
        and "duration_ms=" in rec.message
        for rec in ast_logs
    )
    assert all("SECRET_AST_VAR" not in rec.message for rec in ast_logs)

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    assert "qyverixai_ast_analyses_total" in metrics_res.text
    assert "qyverixai_ast_analysis_duration_seconds" in metrics_res.text


def test_ast_analyzer_syntax_error_and_degraded_parse_outcomes(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_syntax_ast = _counter_value("analyze_python_ast", "syntax_error")
    before_syntax_analyze = _counter_value("analyze", "syntax_error")
    before_degraded = _counter_value("analyze_python_ast", "degraded_parse")

    with caplog.at_level(logging.DEBUG, logger="app.services.ast_analyzer"):
        issues = ast_analyzer.analyze_python_ast("def broken(:\n    pass\n")
        assert len(issues) == 1
        assert issues[0]["type"] == "Syntax Error"

        with pytest.raises(SyntaxError):
            ast_analyzer.analyze("def broken(:\n    pass\n")

    assert _counter_value("analyze_python_ast", "syntax_error") == before_syntax_ast + 1
    assert _counter_value("analyze", "syntax_error") == before_syntax_analyze + 1
    assert any(
        "ast_analysis_syntax_error entrypoint=analyze_python_ast" in rec.message
        for rec in caplog.records
    )

    real_parse = ast.parse

    def _fail_whole_source(source, *args, **kwargs):
        if source.startswith("SECRET_FULL_SOURCE = 1\n"):
            raise RecursionError("simulated deep tree")
        return real_parse(source, *args, **kwargs)

    monkeypatch.setattr(ast, "parse", _fail_whole_source)

    with caplog.at_level(logging.WARNING, logger="app.services.ast_analyzer"):
        degraded_issues = ast_analyzer.analyze_python_ast(
            "SECRET_FULL_SOURCE = 1\neval('1')\n"
        )

    assert any(i["type"] == "Eval Usage" for i in degraded_issues)
    assert _counter_value("analyze_python_ast", "degraded_parse") == before_degraded + 1
    assert any(
        "ast_parse_degraded error_type=RecursionError" in rec.message
        for rec in caplog.records
    )
    assert "SECRET_FULL_SOURCE" not in caplog.text


def test_ast_analyzer_metrics_disabled_skips_prometheus(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")

    before = _counter_value("analyze_python_ast", "success")
    before_duration = _duration_count("analyze_python_ast")

    ast_analyzer.analyze_python_ast("x = 1\n")

    assert _counter_value("analyze_python_ast", "success") == before
    assert _duration_count("analyze_python_ast") == before_duration
    assert client.get("/metrics").status_code == 404
