"""Tests for analyze router Prometheus observability metrics."""

from __future__ import annotations

import os
import sys
from unittest.mock import PropertyMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest  # noqa: E402
from app import observability  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import analyze as analyze_router  # noqa: E402
from app.services.cache import cache  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def _isolate_analyze_state():
    """Reset in-memory cache and stub external dependencies for deterministic tests."""
    cache.clear_memory()
    with (
        patch.object(
            type(analyze_router.llm_analysis_client),
            "enabled",
            new_callable=PropertyMock,
            return_value=False,
        ),
        patch.object(analyze_router, "correlate_vulnerabilities", return_value=[]),
        patch("app.services.cache.settings.cache_enabled", True),
        patch("app.services.cache.settings.cache_ttl_seconds", 300),
    ):
        yield
    cache.clear_memory()


def _counter_value(counter, **labels) -> float:
    return counter.labels(**labels)._value.get()


def _histogram_count(histogram, **labels) -> float:
    return sum(
        sample.value
        for metric in histogram.collect()
        for sample in metric.samples
        if sample.name.endswith("_count")
        and all(sample.labels.get(k) == v for k, v in labels.items())
    )


def test_post_analyze_records_cache_miss_and_hit_metrics(monkeypatch):
    """Repeated POST /analyze/ requests record miss+duration first, then hit without uncached duration."""
    monkeypatch.setenv("METRICS_ENABLED", "true")

    unique_marker = "secret_user_snippet_marker_xyz"
    payload = {
        "code": f"def {unique_marker}(x):\n    return x + 1\n",
        "language": "python",
    }

    miss_before = _counter_value(
        observability.ANALYZE_CACHE_REQUESTS_TOTAL,
        mode="rule-based",
        outcome="miss",
    )
    hit_before = _counter_value(
        observability.ANALYZE_CACHE_REQUESTS_TOTAL,
        mode="rule-based",
        outcome="hit",
    )
    duration_count_before = _histogram_count(
        observability.ANALYZE_UNCACHED_DURATION_SECONDS,
        mode="rule-based",
    )

    first = client.post("/analyze/", json=payload)
    assert first.status_code == 200
    assert first.headers.get("X-Cache") == "MISS"

    assert (
        _counter_value(
            observability.ANALYZE_CACHE_REQUESTS_TOTAL,
            mode="rule-based",
            outcome="miss",
        )
        == miss_before + 1
    )
    assert (
        _counter_value(
            observability.ANALYZE_CACHE_REQUESTS_TOTAL,
            mode="rule-based",
            outcome="hit",
        )
        == hit_before
    )
    assert (
        _histogram_count(
            observability.ANALYZE_UNCACHED_DURATION_SECONDS,
            mode="rule-based",
        )
        == duration_count_before + 1
    )

    second = client.post("/analyze/", json=payload)
    assert second.status_code == 200
    assert second.headers.get("X-Cache") == "HIT"

    assert (
        _counter_value(
            observability.ANALYZE_CACHE_REQUESTS_TOTAL,
            mode="rule-based",
            outcome="miss",
        )
        == miss_before + 1
    )
    assert (
        _counter_value(
            observability.ANALYZE_CACHE_REQUESTS_TOTAL,
            mode="rule-based",
            outcome="hit",
        )
        == hit_before + 1
    )
    assert (
        _histogram_count(
            observability.ANALYZE_UNCACHED_DURATION_SECONDS,
            mode="rule-based",
        )
        == duration_count_before + 1
    )

    metrics_response = client.get("/metrics")
    assert metrics_response.status_code == 200
    metrics_text = metrics_response.text
    assert "qyverixai_analyze_cache_requests_total" in metrics_text
    assert "qyverixai_analyze_uncached_duration_seconds" in metrics_text
    assert unique_marker not in metrics_text


def test_post_analyze_skips_metrics_when_disabled(monkeypatch):
    """When METRICS_ENABLED=false, POST /analyze/ does not increment metrics and /metrics returns 404."""
    monkeypatch.setenv("METRICS_ENABLED", "false")

    miss_before = _counter_value(
        observability.ANALYZE_CACHE_REQUESTS_TOTAL,
        mode="rule-based",
        outcome="miss",
    )
    duration_count_before = _histogram_count(
        observability.ANALYZE_UNCACHED_DURATION_SECONDS,
        mode="rule-based",
    )

    res = client.post(
        "/analyze/",
        json={"code": "x = 10\ny = 20\n", "language": "python"},
    )
    assert res.status_code == 200
    assert (
        _counter_value(
            observability.ANALYZE_CACHE_REQUESTS_TOTAL,
            mode="rule-based",
            outcome="miss",
        )
        == miss_before
    )
    assert (
        _histogram_count(
            observability.ANALYZE_UNCACHED_DURATION_SECONDS,
            mode="rule-based",
        )
        == duration_count_before
    )

    metrics_response = client.get("/metrics")
    assert metrics_response.status_code == 404
