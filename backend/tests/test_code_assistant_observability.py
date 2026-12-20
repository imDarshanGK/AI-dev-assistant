"""Tests for code assistant service observability metrics."""

from __future__ import annotations

import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402
from app.services import code_assistant  # noqa: E402

client = TestClient(app)


def test_code_assistant_observability_metrics_recorded(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    code = "def add(a, b):\n    return a + b\n"
    code_assistant.run_bug_detection(code, "Python")
    code_assistant.run_suggestions(code, "Python")
    code_assistant.run_explanation(code, "Python")
    code_assistant.full_analysis(code, "Python")

    response = client.get("/metrics")
    assert response.status_code == 200
    metrics_text = response.text

    assert "qyverixai_code_assistant_operations_total" in metrics_text
    assert "qyverixai_code_assistant_operation_duration_seconds" in metrics_text
    for op in (
        "run_bug_detection",
        "run_suggestions",
        "run_explanation",
        "full_analysis",
    ):
        assert f'operation="{op}"' in metrics_text
    assert 'status="success"' in metrics_text


def test_code_assistant_observability_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")

    code_assistant.run_explanation("x = 1\n", "Python")
    response = client.get("/metrics")
    assert response.status_code == 404
