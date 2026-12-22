"""Redis failures must preserve the cache's dictionary-or-miss contract."""

from unittest.mock import Mock, call, patch

import pytest
from app.config import settings
from app.services.cache import AppCache


@pytest.fixture
def cache(monkeypatch: pytest.MonkeyPatch) -> AppCache:
    """Start in memory so tests can seed a fallback without a Redis server."""
    monkeypatch.setattr(settings, "redis_url", None)
    monkeypatch.setattr(settings, "cache_enabled", True)
    monkeypatch.setattr(settings, "cache_ttl_seconds", 60)
    return AppCache()


@pytest.mark.parametrize("raw", [b"[]", b"null", b"42", b'"text"', b"{", b"\xff"])
def test_invalid_redis_value_uses_memory(cache: AppCache, raw: bytes) -> None:
    """Unusable entries fall back to memory or become a miss."""
    cache.set("analysis", "example", {"result": "local"})
    cache._redis_client = Mock()
    cache._redis_client.get.return_value = raw

    assert cache.get("analysis", "example") == {"result": "local"}
    assert cache.get("analysis", "other") is None


def test_empty_redis_object_is_a_hit(cache: AppCache) -> None:
    """Even an empty JSON object takes precedence over the local copy."""
    cache.set("analysis", "example", {"result": "local"})
    cache._redis_client = Mock()
    cache._redis_client.get.return_value = b"{}"

    assert cache.get("analysis", "example") == {}


def test_redis_timeout_logs_only_operation_and_error_type(cache: AppCache) -> None:
    """A failed write remains readable locally without logging provider details."""
    cache._redis_client = Mock()
    cache._redis_client.setex.side_effect = TimeoutError("private write details")
    cache._redis_client.get.side_effect = TimeoutError("private read details")

    with patch("app.services.cache.logger") as logger:
        cache.set("analysis", "example", {"result": "local"})
        assert cache.get("analysis", "example") == {"result": "local"}

    assert logger.warning.call_args_list == [
        call("redis_set_failed error=%s", "TimeoutError"),
        call("redis_get_failed error=%s", "TimeoutError"),
    ]


def test_redis_init_failure_keeps_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    """A provider setup error must leave the memory backend usable."""
    monkeypatch.setattr(settings, "redis_url", "redis://localhost")
    redis = Mock()
    redis.Redis.from_url.side_effect = ValueError("private connection details")
    with (
        patch.dict("sys.modules", {"redis": redis}),
        patch("app.services.cache.logger") as logger,
    ):
        assert AppCache().backend == "memory"

    logger.warning.assert_called_once_with("redis_init_failed error=%s", "ValueError")
