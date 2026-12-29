import hashlib
import json
import logging
import time
from collections import OrderedDict
from threading import Lock
from typing import Literal

from ..config import settings
from ..observability import (
    CACHE_EVICTIONS_TOTAL,
    CACHE_OPERATION_DURATION_SECONDS,
    CACHE_OPERATIONS_TOTAL,
    metrics_enabled,
)

logger = logging.getLogger("ai_assistant.api")


def _record_cache_metric(
    operation: str, backend: str, outcome: str, start_time: float
) -> None:
    """Record cache operation count and latency when metrics are enabled."""
    if not metrics_enabled():
        return
    duration = max(0.0, time.perf_counter() - start_time)
    CACHE_OPERATION_DURATION_SECONDS.labels(
        operation=operation, backend=backend
    ).observe(duration)
    CACHE_OPERATIONS_TOTAL.labels(
        operation=operation, backend=backend, outcome=outcome
    ).inc()


def _is_cache_enabled() -> bool:
    """Check if cache is enabled via settings, returning True as default."""
    try:
        return bool(getattr(settings, "cache_enabled", True))
    except Exception:  # noqa: BLE001
        return True


class AppCache:
    def __init__(self):
        self._memory_store: OrderedDict[str, tuple[float, dict]] = OrderedDict()
        self._memory_lock = Lock()
        self._redis_client = None
        self._backend = "memory"

        if settings.redis_url:
            try:
                import redis

                self._redis_client = redis.Redis.from_url(settings.redis_url)
                self._backend = "redis"
            except Exception as exc:  # noqa: BLE001
                logger.warning("redis_init_failed detail=%s", str(exc))

    @property
    def backend(self) -> str:
        return self._backend

    def _make_key(self, namespace: str, key: str):
        return self._get_valid_key(namespace, key)

    def _get_valid_key(self, namespace: str, key: str) -> str | None:
        if not _is_cache_enabled():
            return None

        ns = _validate_non_empty_str(namespace, "namespace")
        k = _validate_non_empty_str(key, "key")
        digest = hashlib.sha256(k.encode("utf-8")).hexdigest()
        return f"ai-assistant:v2:{ns}:{digest}"

    def _prepare_cache_key(
        self,
        operation: Literal["get", "set"],
        namespace: str,
        key: str,
        start_time: float,
        payload: object = None,
    ) -> str | None:
        """Validate inputs and record operations that stop before backend access."""
        try:
            if operation == "set":
                # Writes validate the payload even when caching is disabled.
                _validate_payload(payload)
            cache_key = self._get_valid_key(namespace, key)
        except CacheValidationError:
            _record_cache_metric(
                operation, self._backend, "validation_error", start_time
            )
            raise

        if cache_key is None:
            _record_cache_metric(operation, "disabled", "skipped", start_time)
        return cache_key

    def get(self, namespace: str, key: str):
        start_time = time.perf_counter()
        cache_key = self._prepare_cache_key("get", namespace, key, start_time)
        if cache_key is None:
            return None

        if self._redis_client is not None:
            try:
                raw = self._redis_client.get(cache_key)
                if raw:
                    if isinstance(raw, (bytes, bytearray)):
                        raw = raw.decode("utf-8")
                    payload = json.loads(raw)
                    _record_cache_metric("get", "redis", "hit", start_time)
                    return payload
            except Exception as exc:  # noqa: BLE001
                logger.warning("redis_get_failed key=%s detail=%s", cache_key, str(exc))
                _record_cache_metric("get", "redis", "error", start_time)

        with self._memory_lock:
            record = self._memory_store.get(cache_key)
            if not record:
                _record_cache_metric("get", self._backend, "miss", start_time)
                return None

            expires_at, payload = record
            if time.time() >= expires_at:
                self._memory_store.pop(cache_key, None)
                _record_cache_metric("get", "memory", "miss", start_time)
                return None

            self._memory_store.move_to_end(cache_key)
            _record_cache_metric("get", "memory", "hit", start_time)
            return payload

    def set(self, namespace: str, key: str, payload: dict) -> None:
        start_time = time.perf_counter()
        cache_key = self._prepare_cache_key("set", namespace, key, start_time, payload)
        if cache_key is None:
            return

        ttl = int(getattr(settings, "cache_ttl_seconds", 0) or 0)

        if self._redis_client is not None:
            try:
                if ttl > 0:
                    self._redis_client.setex(cache_key, ttl, json.dumps(payload))
                else:
                    self._redis_client.set(cache_key, json.dumps(payload))
                _record_cache_metric("set", "redis", "stored", start_time)
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("redis_set_failed key=%s detail=%s", cache_key, str(exc))
                _record_cache_metric("set", "redis", "error", start_time)

        if ttl <= 0:
            expires_at = 0.0  # Expire immediately!
        else:
            expires_at = time.time() + ttl

        with self._memory_lock:
            self._memory_store.pop(cache_key, None)
            self._memory_store[cache_key] = (expires_at, payload)
            self._memory_store.move_to_end(cache_key)

            while len(self._memory_store) > getattr(settings, "cache_max_entries", 100):
                self._memory_store.popitem(last=False)
                if metrics_enabled():
                    CACHE_EVICTIONS_TOTAL.inc()

        _record_cache_metric("set", "memory", "stored", start_time)

    def clear_memory(self) -> None:
        with self._memory_lock:
            self._memory_store.clear()


cache = AppCache()


class CacheValidationError(ValueError):
    """Raised when cache inputs are missing, malformed, or outside bounds."""


def _validate_non_empty_str(value: object, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CacheValidationError(f"{field_name} must be a non-empty string")
    return value


def _validate_payload(payload: object) -> dict:
    if not isinstance(payload, dict):
        raise CacheValidationError("payload must be a dict")
    try:
        json.dumps(payload)
    except (TypeError, ValueError) as exc:
        raise CacheValidationError("payload must be JSON-serializable") from exc
    return payload


__all__ = ["AppCache", "CacheValidationError", "cache"]
