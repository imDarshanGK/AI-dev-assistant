"""Regression tests for cache error handling, redaction, and endpoint fallback."""

from __future__ import annotations

from unittest.mock import Mock, patch

import pytest
from app.config import settings
from app.main import app
from app.services.cache import AppCache
from fastapi.testclient import TestClient

client = TestClient(app)


@pytest.fixture
def configured_cache(monkeypatch: pytest.MonkeyPatch) -> AppCache:
    """Create a fresh cache instance in memory mode with cache enabled."""
    monkeypatch.setattr(settings, "redis_url", None)
    monkeypatch.setattr(settings, "cache_enabled", True)
    monkeypatch.setattr(settings, "cache_ttl_seconds", 60)
    monkeypatch.setattr(settings, "cache_max_entries", 50)
    return AppCache()


def test_redis_init_failure_redacts_connection_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provider init errors must stay on memory and never log secret URL details."""
    monkeypatch.setattr(
        settings, "redis_url", "redis://:supersecret@internal-host:6379/0"
    )
    fake_redis = Mock()
    fake_redis.Redis.from_url.side_effect = ConnectionError(
        "failed connecting to redis://:supersecret@internal-host:6379/0"
    )

    with (
        patch.dict("sys.modules", {"redis": fake_redis}),
        patch("app.services.cache.logger") as mock_logger,
    ):
        instance = AppCache()

    assert instance.backend == "memory"
    mock_logger.warning.assert_called_once_with(
        "redis_init_failed kind=%s error=%s",
        "provider",
        "ConnectionError",
    )


@pytest.mark.parametrize("raw", [b"[]", b"null", b"42", b'"text"', b"{", b"\xff"])
def test_non_object_or_corrupt_redis_value_falls_back_cleanly(
    configured_cache: AppCache, raw: bytes
) -> None:
    """Malformed or non-dict Redis payloads never break the dict-or-None contract."""
    configured_cache.set("analysis", "k1", {"result": "from-memory"})
    configured_cache._redis_client = Mock()
    configured_cache._redis_client.get.return_value = raw

    with patch("app.services.cache.logger") as mock_logger:
        assert configured_cache.get("analysis", "k1") == {"result": "from-memory"}
        assert configured_cache.get("analysis", "missing") is None

    assert mock_logger.warning.called


def test_redis_timeout_falls_back_and_omits_keys_and_messages(
    configured_cache: AppCache,
) -> None:
    """Timeout errors fall back cleanly and log only category and exception class."""
    configured_cache._redis_client = Mock()
    configured_cache._redis_client.setex.side_effect = TimeoutError(
        "secret-redis-host:6379 timed out"
    )
    configured_cache._redis_client.get.side_effect = TimeoutError(
        "secret-redis-host:6379 read timed out"
    )

    with patch("app.services.cache.logger") as mock_logger:
        configured_cache.set("analysis", "sensitive-code-key", {"ok": True})
        assert configured_cache.get("analysis", "sensitive-code-key") == {"ok": True}

    assert mock_logger.warning.call_count == 2
    assert mock_logger.warning.call_args_list[0].args == (
        "redis_set_failed kind=%s error=%s",
        "timeout",
        "TimeoutError",
    )
    assert mock_logger.warning.call_args_list[1].args == (
        "redis_get_failed kind=%s error=%s",
        "timeout",
        "TimeoutError",
    )


def test_invalid_ttl_and_max_entries_settings_do_not_crash_set(
    configured_cache: AppCache, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Malformed TTL or max-entries settings degrade cleanly without raising."""
    monkeypatch.setattr(settings, "cache_ttl_seconds", "not-an-int")
    monkeypatch.setattr(settings, "cache_max_entries", "bad-limit")

    with patch("app.services.cache.logger") as mock_logger:
        configured_cache.set("analysis", "k1", {"ok": True})

    assert configured_cache.get("analysis", "k1") is None
    assert mock_logger.warning.call_count == 2


def test_memory_persistence_error_degrades_gracefully(
    configured_cache: AppCache,
) -> None:
    """Persistence failures in memory storage do not raise unhandled exceptions."""
    broken_store = Mock()
    broken_store.get.side_effect = OSError("memory store corrupted")
    broken_store.pop.side_effect = OSError("memory store corrupted")
    configured_cache._memory_store = broken_store

    with patch("app.services.cache.logger") as mock_logger:
        configured_cache.set("analysis", "k1", {"ok": True})
        assert configured_cache.get("analysis", "k1") is None

    assert mock_logger.warning.call_count == 2
    assert mock_logger.warning.call_args_list[0].args == (
        "memory_set_failed kind=%s error=%s",
        "persistence",
        "OSError",
    )
    assert mock_logger.warning.call_args_list[1].args == (
        "memory_get_failed kind=%s error=%s",
        "persistence",
        "OSError",
    )


def test_corrupt_in_memory_entry_is_evicted_and_returns_none(
    configured_cache: AppCache,
) -> None:
    """Corrupted non-dict records stored in memory must not leak invalid shapes."""
    key = configured_cache._make_key("analysis", "k1")
    configured_cache._memory_store[key] = (
        9_999_999_999.0,
        ["not-a-dict"],  # type: ignore[assignment]
    )

    assert configured_cache.get("analysis", "k1") is None
    assert key not in configured_cache._memory_store


def test_analyze_endpoint_survives_cache_read_write_and_shape_failures() -> None:
    """POST /analyze/ must return valid 200 responses even if cache reads/writes fail."""
    payload = {"code": "def add(a, b):\n    return a + b\n", "language": "python"}

    with (
        patch("app.routers.analyze.cache.get", side_effect=RuntimeError("cache down")),
        patch("app.routers.analyze.cache.set", side_effect=OSError("disk full")),
    ):
        resp = client.post("/analyze/", json=payload)

    assert resp.status_code == 200
    assert resp.headers["X-Cache"] == "MISS"
    assert "debugging" in resp.json()

    with (
        patch("app.routers.analyze.cache.get", return_value=["bad-shape"]),
        patch("app.routers.analyze.cache.set"),
    ):
        resp_bad_shape = client.post("/analyze/", json=payload)

    assert resp_bad_shape.status_code == 200
    assert resp_bad_shape.headers["X-Cache"] == "MISS"
    assert "debugging" in resp_bad_shape.json()
