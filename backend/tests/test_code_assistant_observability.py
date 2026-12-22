"""Tests for code assistant service observability metrics."""

from __future__ import annotations

import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402
from app.observability import SUGGESTIONS_PER_RESPONSE  # noqa: E402
from app.services import code_assistant  # noqa: E402

client = TestClient(app)


def _suggestion_histogram_totals():
    samples = {
        sample.name: sample.value
        for metric in SUGGESTIONS_PER_RESPONSE.collect()
        for sample in metric.samples
    }
    return (
        samples["qyverixai_suggestions_per_response_count"],
        samples["qyverixai_suggestions_per_response_sum"],
    )


def test_code_assistant_observability_metrics_recorded(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    code = "def add(a, b):\n    return a + b\n"
    code_assistant.run_bug_detection(code, "Python")
    before_count, before_sum = _suggestion_histogram_totals()
    result = code_assistant.run_suggestions(code, "Python")
    after_count, after_sum = _suggestion_histogram_totals()
    code_assistant.run_explanation(code, "Python")
    code_assistant.full_analysis(code, "Python")

    assert after_count == before_count + 1
    assert after_sum == before_sum + len(result["suggestions"])

    response = client.get("/metrics")
    assert response.status_code == 200
    metrics_text = response.text

    assert "qyverixai_code_assistant_operations_total" in metrics_text
    assert "qyverixai_code_assistant_operation_duration_seconds" in metrics_text
    assert "qyverixai_suggestions_per_response" in metrics_text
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

    before_count, before_sum = _suggestion_histogram_totals()
    code_assistant.run_suggestions("def add(a, b):\n    return a + b\n", "Python")
    after_count, after_sum = _suggestion_histogram_totals()
    code_assistant.run_explanation("x = 1\n", "Python")

    assert (after_count, after_sum) == (before_count, before_sum)

    response = client.get("/metrics")
    assert response.status_code == 404
