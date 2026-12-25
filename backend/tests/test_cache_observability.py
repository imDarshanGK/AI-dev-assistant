"""Tests for cache service observability metrics."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest
from app import observability
from app.main import app
from app.services.cache import AppCache, CacheValidationError
from fastapi.testclient import TestClient

client = TestClient(app)


def _counter_value(counter, **labels) -> float:
    if labels:
        return counter.labels(**labels)._value.get()
    return counter._value.get()


def _duration_count(operation: str, backend: str) -> float:
    for metric in observability.CACHE_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name == "qyverixai_cache_operation_duration_seconds_count"
                and sample.labels.get("operation") == operation
                and sample.labels.get("backend") == backend
            ):
                return sample.value
    return 0.0


def _make_memory_cache() -> AppCache:
    with patch("app.services.cache.settings") as mock_settings:
        mock_settings.redis_url = None
        return AppCache()


def test_memory_cache_hit_miss_store_and_eviction_metrics(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    cache = _make_memory_cache()

    before_miss = _counter_value(
        observability.CACHE_OPERATIONS_TOTAL,
        operation="get",
        backend="memory",
        outcome="miss",
    )
    before_stored = _counter_value(
        observability.CACHE_OPERATIONS_TOTAL,
        operation="set",
        backend="memory",
        outcome="stored",
    )
    before_hit = _counter_value(
        observability.CACHE_OPERATIONS_TOTAL,
        operation="get",
        backend="memory",
        outcome="hit",
    )
    before_evict = _counter_value(observability.CACHE_EVICTIONS_TOTAL)
    before_get_dur = _duration_count("get", "memory")

    with (
        patch("app.services.cache.settings.cache_enabled", True),
        patch("app.services.cache.settings.cache_ttl_seconds", 60),
        patch("app.services.cache.settings.cache_max_entries", 1),
    ):
        assert cache.get("analyze", "k1") is None
        cache.set("analyze", "k1", {"ok": 1})
        assert cache.get("analyze", "k1") == {"ok": 1}
        cache.set("analyze", "k2", {"ok": 2})

    assert (
        _counter_value(
            observability.CACHE_OPERATIONS_TOTAL,
            operation="get",
            backend="memory",
            outcome="miss",
        )
        == before_miss + 1
    )
    assert (
        _counter_value(
            observability.CACHE_OPERATIONS_TOTAL,
            operation="set",
            backend="memory",
            outcome="stored",
        )
        == before_stored + 2
    )
    assert (
        _counter_value(
            observability.CACHE_OPERATIONS_TOTAL,
            operation="get",
            backend="memory",
            outcome="hit",
        )
        == before_hit + 1
    )
    assert _counter_value(observability.CACHE_EVICTIONS_TOTAL) == before_evict + 1
    assert _duration_count("get", "memory") == before_get_dur + 2

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "qyverixai_cache_operations_total" in metrics_resp.text
    assert "qyverixai_cache_operation_duration_seconds" in metrics_resp.text
    assert "qyverixai_cache_evictions_total" in metrics_resp.text


def test_cache_validation_and_redis_error_metrics(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    cache = _make_memory_cache()
    fake_redis = MagicMock()
    fake_redis.get.side_effect = RuntimeError("redis down")
    fake_redis.setex.side_effect = RuntimeError("redis write down")
    cache._redis_client = fake_redis
    cache._backend = "redis"

    before_val_err = _counter_value(
        observability.CACHE_OPERATIONS_TOTAL,
        operation="set",
        backend="redis",
        outcome="validation_error",
    )
    before_redis_get_err = _counter_value(
        observability.CACHE_OPERATIONS_TOTAL,
        operation="get",
        backend="redis",
        outcome="error",
    )
    before_redis_set_err = _counter_value(
        observability.CACHE_OPERATIONS_TOTAL,
        operation="set",
        backend="redis",
        outcome="error",
    )

    with (
        patch("app.services.cache.settings.cache_enabled", True),
        patch("app.services.cache.settings.cache_ttl_seconds", 60),
        patch("app.services.cache.settings.cache_max_entries", 10),
    ):
        with pytest.raises(CacheValidationError):
            cache.set("analyze", "k", "not-a-dict")  # type: ignore[arg-type]

        cache.set("analyze", "k1", {"fallback": True})
        assert cache.get("analyze", "k1") == {"fallback": True}

    assert (
        _counter_value(
            observability.CACHE_OPERATIONS_TOTAL,
            operation="set",
            backend="redis",
            outcome="validation_error",
        )
        == before_val_err + 1
    )
    assert (
        _counter_value(
            observability.CACHE_OPERATIONS_TOTAL,
            operation="get",
            backend="redis",
            outcome="error",
        )
        == before_redis_get_err + 1
    )
    assert (
        _counter_value(
            observability.CACHE_OPERATIONS_TOTAL,
            operation="set",
            backend="redis",
            outcome="error",
        )
        == before_redis_set_err + 1
    )


def test_cache_respects_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    cache = _make_memory_cache()

    before = _counter_value(
        observability.CACHE_OPERATIONS_TOTAL,
        operation="get",
        backend="memory",
        outcome="hit",
    )
    with (
        patch("app.services.cache.settings.cache_enabled", True),
        patch("app.services.cache.settings.cache_ttl_seconds", 60),
        patch("app.services.cache.settings.cache_max_entries", 10),
    ):
        cache.set("analyze", "k1", {"ok": True})
        assert cache.get("analyze", "k1") == {"ok": True}

    assert (
        _counter_value(
            observability.CACHE_OPERATIONS_TOTAL,
            operation="get",
            backend="memory",
            outcome="hit",
        )
        == before
    )
