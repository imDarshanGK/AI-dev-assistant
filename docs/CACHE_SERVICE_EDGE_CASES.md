# Cache Service (`AppCache`) Edge Cases & Caveats

- **Disabling the cache (`cache_enabled`)**: Defaults to `True`. If `getattr(settings, "cache_enabled", True)` is falsy, `_get_valid_key()` returns `None` and both `get()` and `set()` act as no-ops. If reading `cache_enabled` raises an exception, it defaults back to `True`.

- **Key construction & input assumptions**:
  - `_make_key(namespace, key)` delegates directly to `_get_valid_key(namespace, key)`.
  - `key` must be UTF-8 encodable (`key.encode("utf-8")`); non-string or `None` keys raise before lookup.
  - `namespace` is interpolated directly into `ai-assistant:v2:{namespace}:{digest}` without validation or escaping.

- **TTL handling (`cache_ttl_seconds`)**:
  - Coerced via `int(getattr(settings, "cache_ttl_seconds", 0) or 0)`. Non-numeric values raise `ValueError` outside the Redis `try` block.
  - **In-memory**: When `ttl <= 0`, `expires_at` is set to `0.0`, so `time.time() >= expires_at` is immediately true and the next `get()` pops the entry and returns `None`.
  - **Redis**: When `ttl <= 0`, `set()` is called instead of `setex()`, storing the key with no expiration.

- **Memory eviction (`cache_max_entries`)**:
  - Defaults to `100` entries using `OrderedDict` LRU ordering (`move_to_end()` on hit/insert, `popitem(last=False)` to evict).
  - Applies only to `_memory_store` under `self._memory_lock`, not to Redis.
  - If `cache_max_entries` is `0` or negative, `while len(self._memory_store) > ...` evicts the newly inserted entry as well.

- **Redis initialization & backend state**:
  - `AppCache.backend` exposes `self._backend`, starting at `"memory"`.
  - If `settings.redis_url` is set and `import redis` or `redis.Redis.from_url()` raises, `AppCache` logs `redis_init_failed` on `"ai_assistant.api"` and stays on `"memory"` with `self._redis_client = None` until process restart.
- **Fallback & serialization behavior**:
  - **No dual-write**: A successful Redis `set()` returns early without populating `_memory_store`.
  - **Read path**: Redis misses still check `_memory_store`. Errors in Redis `get()`, UTF-8 decoding, or `json.loads()` log `redis_get_failed` and fall back to `_memory_store` (which may be empty or stale).
  - Only JSON objects count as Redis hits. Arrays, scalars and `null` fall back to memory. Redis warnings identify the operation and error type without printing keys or exception messages.
  - **Write path**: Errors in `json.dumps(payload)` or Redis `set()`/`setex()` log `redis_set_failed` and fall back to `_memory_store`.
  - **Serialization mismatch**: `_memory_store` retains the raw `payload` reference (no JSON round-trip), whereas Redis stores serialized JSON.
- **Invalidation scope**: There is no per-key delete method. `clear_memory()` clears only `_memory_store` under `self._memory_lock` and does not delete or expire keys in Redis.
