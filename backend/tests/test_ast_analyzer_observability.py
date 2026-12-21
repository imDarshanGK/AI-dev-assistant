"""Tests for AST analyzer service observability metrics."""

from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402
from app.services import ast_analyzer, code_assistant  # noqa: E402

client = TestClient(app)


def _op_count(operation: str, status: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_ast_analyzer_operations_total",
            {"operation": operation, "status": status},
        )
        or 0.0
    )


def _duration_count(operation: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_ast_analyzer_operation_duration_seconds_count",
            {"operation": operation},
        )
        or 0.0
    )


def test_ast_analyzer_observability_metrics_recorded(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    code = "import os\ndef add(a, b=[]):\n    return a\n"

    before_ast_ok = _op_count("analyze_python_ast", "success")
    before_ast_dur = _duration_count("analyze_python_ast")
    before_analyze_ok = _op_count("analyze", "success")
    before_analyze_dur = _duration_count("analyze")

    ast_analyzer.analyze_python_ast(code)
    ast_analyzer.analyze(code)

    assert _op_count("analyze_python_ast", "success") == before_ast_ok + 1
    assert _duration_count("analyze_python_ast") == before_ast_dur + 1
    assert _op_count("analyze", "success") == before_analyze_ok + 1
    assert _duration_count("analyze") == before_analyze_dur + 1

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
    before_dur = _duration_count("analyze")

    with pytest.raises(SyntaxError):
        ast_analyzer.analyze("def broken(:\n    pass\n")

    assert _op_count("analyze", "error") == before_err + 1
    assert _duration_count("analyze") == before_dur + 1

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
    before_ast_dur = _duration_count("analyze_python_ast")
    before_analyze_ok = _op_count("analyze", "success")
    before_analyze_err = _op_count("analyze", "error")
    before_analyze_dur = _duration_count("analyze")

    ast_analyzer.analyze_python_ast("x = 1\n")
    ast_analyzer.analyze("x = 1\n")
    with pytest.raises(SyntaxError):
        ast_analyzer.analyze("def broken(:\n")

    assert _op_count("analyze_python_ast", "success") == before_ast_ok
    assert _duration_count("analyze_python_ast") == before_ast_dur
    assert _op_count("analyze", "success") == before_analyze_ok
    assert _op_count("analyze", "error") == before_analyze_err
    assert _duration_count("analyze") == before_analyze_dur

    response = client.get("/metrics")
    assert response.status_code == 404
