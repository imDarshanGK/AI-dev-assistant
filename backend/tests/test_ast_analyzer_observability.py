"""Tests for AST analyzer observability metrics and structured logging."""

from __future__ import annotations

import ast
import logging
import os
import sys

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import main as app_main  # noqa: E402
from app.observability import (  # noqa: E402
    AST_ANALYSES_TOTAL,
    AST_ANALYSIS_DURATION_SECONDS,
)
from app.services import ast_analyzer, code_assistant  # noqa: E402

client = TestClient(app_main.app, raise_server_exceptions=False)


def _op_count(operation: str, status: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_ast_analyzer_operations_total",
            {"operation": operation, "status": status},
        )
        or 0.0
    )


def _analyzer_duration_count(operation: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_ast_analyzer_operation_duration_seconds_count",
            {"operation": operation},
        )
        or 0.0
    )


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


def test_ast_analyzer_observability_metrics_recorded(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    code = "import os\ndef add(a, b=[]):\n    return a\n"

    before_ast_ok = _op_count("analyze_python_ast", "success")
    before_ast_dur = _analyzer_duration_count("analyze_python_ast")
    before_analyze_ok = _op_count("analyze", "success")
    before_analyze_dur = _analyzer_duration_count("analyze")

    ast_analyzer.analyze_python_ast(code)
    ast_analyzer.analyze(code)

    assert _op_count("analyze_python_ast", "success") == before_ast_ok + 1
    assert _analyzer_duration_count("analyze_python_ast") == before_ast_dur + 1
    assert _op_count("analyze", "success") == before_analyze_ok + 1
    assert _analyzer_duration_count("analyze") == before_analyze_dur + 1

    response = client.get("/metrics")
    assert response.status_code == 200
    metrics_text = response.text

    assert "qyverixai_ast_analyzer_operations_total" in metrics_text
    assert "qyverixai_ast_analyzer_operation_duration_seconds" in metrics_text
    assert 'operation="analyze_python_ast"' in metrics_text
    assert 'operation="analyze"' in metrics_text
    assert 'status="success"' in metrics_text


def test_ast_analyzer_error_status_recorded_on_exception(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_err = _op_count("analyze", "error")
    before_dur = _analyzer_duration_count("analyze")

    with pytest.raises(SyntaxError):
        ast_analyzer.analyze("def broken(:\n    pass\n")

    assert _op_count("analyze", "error") == before_err + 1
    assert _analyzer_duration_count("analyze") == before_dur + 1

    response = client.get("/metrics")
    assert response.status_code == 200
    assert 'status="error"' in response.text


def test_ast_analyzer_metrics_recorded_via_code_assistant(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_ast_ok = _op_count("analyze_python_ast", "success")
    before_analyze_ok = _op_count("analyze", "success")

    code_assistant.run_bug_detection("def add(a, b):\n    return a + b\n", "Python")

    assert _op_count("analyze_python_ast", "success") == before_ast_ok + 1
    assert _op_count("analyze", "success") == before_analyze_ok + 1


def test_ast_analyzer_observability_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")

    before_ast_ok = _op_count("analyze_python_ast", "success")
    before_ast_dur = _analyzer_duration_count("analyze_python_ast")
    before_analyze_ok = _op_count("analyze", "success")
    before_analyze_err = _op_count("analyze", "error")
    before_analyze_dur = _analyzer_duration_count("analyze")

    ast_analyzer.analyze_python_ast("x = 1\n")
    ast_analyzer.analyze("x = 1\n")
    with pytest.raises(SyntaxError):
        ast_analyzer.analyze("def broken(:\n")

    assert _op_count("analyze_python_ast", "success") == before_ast_ok
    assert _analyzer_duration_count("analyze_python_ast") == before_ast_dur
    assert _op_count("analyze", "success") == before_analyze_ok
    assert _op_count("analyze", "error") == before_analyze_err
    assert _analyzer_duration_count("analyze") == before_analyze_dur

    response = client.get("/metrics")
    assert response.status_code == 404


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
