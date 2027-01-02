"""Tests for line_utils service observability metrics."""

from __future__ import annotations

import os
import re
import sys

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402
from app.services import line_utils  # noqa: E402

client = TestClient(app)


def _op_count(operation: str, status: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_line_utils_operations_total",
            {"operation": operation, "status": status},
        )
        or 0.0
    )


def _duration_count(operation: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_line_utils_operation_duration_seconds_count",
            {"operation": operation},
        )
        or 0.0
    )


def test_line_utils_observability_metrics_recorded(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    code = "def add(a, b):\n    return a + b\n"
    ops = (
        "format_code_snippet",
        "find_lines_matching_pattern",
        "find_function_lines",
        "find_undocumented_lines",
    )
    before_counts = {op: _op_count(op, "success") for op in ops}
    before_durs = {op: _duration_count(op) for op in ops}

    line_utils.format_code_snippet(code, [1])
    line_utils.find_lines_matching_pattern(code, r"return")
    line_utils.find_function_lines(code, "Python")
    line_utils.find_undocumented_lines(code)

    for op in ops:
        assert _op_count(op, "success") == before_counts[op] + 1
        assert _duration_count(op) == before_durs[op] + 1

    response = client.get("/metrics")
    assert response.status_code == 200
    body = response.text
    assert "qyverixai_line_utils_operations_total" in body
    assert "qyverixai_line_utils_operation_duration_seconds" in body
    for op in ops:
        assert f'operation="{op}"' in body
    assert 'status="success"' in body


def test_line_utils_error_status_recorded_on_invalid_regex(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_err = _op_count("find_lines_matching_pattern", "error")
    before_dur = _duration_count("find_lines_matching_pattern")

    with pytest.raises(re.error):
        line_utils.find_lines_matching_pattern("x = 1", "[unclosed")

    assert _op_count("find_lines_matching_pattern", "error") == before_err + 1
    assert _duration_count("find_lines_matching_pattern") == before_dur + 1


def test_line_utils_observability_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")

    before_ok = _op_count("format_code_snippet", "success")
    before_err = _op_count("find_lines_matching_pattern", "error")
    before_dur = _duration_count("format_code_snippet")

    line_utils.format_code_snippet("x = 1\n", [1])
    with pytest.raises(re.error):
        line_utils.find_lines_matching_pattern("x = 1", "[unclosed")

    assert _op_count("format_code_snippet", "success") == before_ok
    assert _op_count("find_lines_matching_pattern", "error") == before_err
    assert _duration_count("format_code_snippet") == before_dur
    assert client.get("/metrics").status_code == 404
