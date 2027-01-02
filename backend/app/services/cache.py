import asyncio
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


def _classify_cache_error(exc: Exception) -> str:
    """Map cache backend exceptions to coarse failure categories without leaking details."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or (
        "timeout" in type(exc).__name__.lower()
    ):
        return "timeout"
    if isinstance(exc, (UnicodeDecodeError, json.JSONDecodeError, TypeError)):
        return "serialization"
    if isinstance(exc, ConnectionError) or exc.__class__.__module__.startswith("redis"):
        return "provider"
    if isinstance(exc, OSError):
        return "persistence"
    return "unexpected"


def _resolve_ttl_seconds() -> int:
    """Read cache TTL safely, falling back to 0 on invalid configuration."""
    try:
        raw_ttl = getattr(settings, "cache_ttl_seconds", 0)
        if raw_ttl is None:
            return 0
        if isinstance(raw_ttl, bool):
            raise TypeError("bool is not a valid TTL")
        return int(raw_ttl)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "cache_config_invalid setting=%s error=%s",
            "cache_ttl_seconds",
            type(exc).__name__,
        )
        return 0


def _resolve_max_entries() -> int:
    """Read max in-memory cache capacity safely, defaulting to 100 when malformed."""
    try:
        raw_limit = getattr(settings, "cache_max_entries", 100)
        if raw_limit is None or isinstance(raw_limit, bool):
            raise TypeError("cache_max_entries must be an integer")
        return int(raw_limit)
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "cache_config_invalid setting=%s error=%s",
            "cache_max_entries",
            type(exc).__name__,
        )
        return 100


class AppCache:
    def __init__(self):
        self._memory_store: OrderedDict[str, tuple[float, dict]] = OrderedDict()
        self._memory_lock = Lock()
        self._redis_client = None
        self._backend = "memory"

        try:
            redis_url = getattr(settings, "redis_url", None)
            if redis_url:
                import redis

                self._redis_client = redis.Redis.from_url(redis_url)
                self._backend = "redis"
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "redis_init_failed kind=%s error=%s",
                _classify_cache_error(exc),
                type(exc).__name__,
            )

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
                    if isinstance(payload, dict):
                        _record_cache_metric("get", "redis", "hit", start_time)
                        return payload
                    logger.warning(
                        "redis_get_failed kind=%s error=%s",
                        "serialization",
                        "invalid_payload_type",
                    )
                    _record_cache_metric("get", "redis", "error", start_time)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "redis_get_failed kind=%s error=%s",
                    _classify_cache_error(exc),
                    type(exc).__name__,
                )
                _record_cache_metric("get", "redis", "error", start_time)

        try:
            with self._memory_lock:
                record = self._memory_store.get(cache_key)
                if not record:
                    _record_cache_metric("get", self._backend, "miss", start_time)
                    return None

                expires_at, payload = record
                if time.time() >= expires_at or not isinstance(payload, dict):
                    self._memory_store.pop(cache_key, None)
                    _record_cache_metric("get", "memory", "miss", start_time)
                    return None

                self._memory_store.move_to_end(cache_key)
                _record_cache_metric("get", "memory", "hit", start_time)
                return payload
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "memory_get_failed kind=%s error=%s",
                _classify_cache_error(exc),
                type(exc).__name__,
            )
            _record_cache_metric("get", "memory", "error", start_time)
            return None

    def set(self, namespace: str, key: str, payload: dict) -> None:
        start_time = time.perf_counter()
        cache_key = self._prepare_cache_key("set", namespace, key, start_time, payload)
        if cache_key is None:
            return

        ttl = _resolve_ttl_seconds()

        if self._redis_client is not None:
            try:
                serialized = json.dumps(payload)
                if ttl > 0:
                    self._redis_client.setex(cache_key, ttl, serialized)
                else:
                    self._redis_client.set(cache_key, serialized)
                _record_cache_metric("set", "redis", "stored", start_time)
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "redis_set_failed kind=%s error=%s",
                    _classify_cache_error(exc),
                    type(exc).__name__,
                )
                _record_cache_metric("set", "redis", "error", start_time)

        if ttl <= 0:
            expires_at = 0.0  # Expire immediately!
        else:
            expires_at = time.time() + ttl

        max_entries = _resolve_max_entries()

        try:
            with self._memory_lock:
                self._memory_store.pop(cache_key, None)
                self._memory_store[cache_key] = (expires_at, payload)
                self._memory_store.move_to_end(cache_key)

                while len(self._memory_store) > max_entries:
                    self._memory_store.popitem(last=False)
                    if metrics_enabled():
                        CACHE_EVICTIONS_TOTAL.inc()

            _record_cache_metric("set", "memory", "stored", start_time)
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "memory_set_failed kind=%s error=%s",
                _classify_cache_error(exc),
                type(exc).__name__,
            )
            _record_cache_metric("set", "memory", "error", start_time)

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
