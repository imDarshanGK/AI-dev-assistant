# Cache Service (`AppCache`) Edge Cases & Caveats

- **Disabling the cache (`cache_enabled`)**: Defaults to `True`. If `getattr(settings, "cache_enabled", True)` is falsy, `_get_valid_key()` returns `None` and both `get()` and `set()` act as no-ops. If reading `cache_enabled` raises an exception, it defaults back to `True`.

- **Key construction & input assumptions**:
  - `_make_key(namespace, key)` delegates directly to `_get_valid_key(namespace, key)`.
  - `key` must be UTF-8 encodable (`key.encode("utf-8")`); non-string or `None` keys raise before lookup.
  - `namespace` is interpolated directly into `ai-assistant:v2:{namespace}:{digest}` without validation or escaping.

- **TTL handling (`cache_ttl_seconds`)**:
  - Invalid or unreadable `cache_ttl_seconds` logs `cache_config_invalid` without internal values and falls back to `0`.
  - **In-memory**: When `ttl <= 0`, `expires_at` is set to `0.0`, so `time.time() >= expires_at` is immediately true and the next `get()` pops the entry and returns `None`.
  - **Redis**: When `ttl <= 0`, `set()` is called instead of `setex()`, storing the key with no expiration.

- **Memory eviction (`cache_max_entries`)**:
  - Defaults to `100` (and falls back to `100` with `cache_config_invalid` if configured with a non-integer or boolean) using `OrderedDict` LRU ordering (`move_to_end()` on hit/insert, `popitem(last=False)` to evict).
  - Applies only to `_memory_store` under `self._memory_lock`, not to Redis.
  - If `cache_max_entries` is `0` or negative, `while len(self._memory_store) > ...` evicts the newly inserted entry as well.

- **Redis initialization & backend state**:
  - `AppCache.backend` exposes `self._backend`, starting at `"memory"`.
  - If `settings.redis_url` is set and `import redis` or `redis.Redis.from_url()` raises, `AppCache` logs `redis_init_failed` (failure kind and error class only, no URL/exception details) on `"ai_assistant.api"` and stays on `"memory"` with `self._redis_client = None` until process restart.
- **Fallback & serialization behavior**:
  - **No dual-write**: A successful Redis `set()` returns early without populating `_memory_store`.
  - **Read path**: Redis misses still check `_memory_store`. Only JSON objects (`dict`) are accepted as hits; non-object values, UTF-8 errors, JSON errors, timeouts, and Redis provider errors log redacted `redis_get_failed` metadata and fall back to `_memory_store` (or `None`).
  - **Write path**: Redis timeouts, provider errors, or write errors log redacted `redis_set_failed` metadata and fall back to `_memory_store`. Memory read/write persistence errors log `memory_get_failed`/`memory_set_failed` without crashing callers.
  - **Serialization mismatch**: `_memory_store` retains the raw `payload` reference (no JSON round-trip), whereas Redis stores serialized JSON.
- **Invalidation scope**: There is no per-key delete method. `clear_memory()` clears only `_memory_store` under `self._memory_lock` and does not delete or expire keys in Redis.
