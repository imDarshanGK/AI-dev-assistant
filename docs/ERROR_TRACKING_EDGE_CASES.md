# Error Tracking Service — Edge Case Reference

How `init_error_tracking()` behaves when Sentry is configured in unusual ways.

**Source:** [`backend/app/services/error_tracking.py`](../backend/app/services/error_tracking.py), [`backend/app/config.py`](../backend/app/config.py)
**Tests:** [`backend/tests/test_error_tracking.py`](../backend/tests/test_error_tracking.py)

---

## Settings

| Variable | Default | Meaning |
|----------|---------|---------|
| `SENTRY_DSN` | not set | Where events are sent. Without a usable value, Sentry stays off. |
| `SENTRY_TRACES_SAMPLE_RATE` | `0.0` | Share of requests to trace, from `0.0` to `1.0`. |

`init_error_tracking()` returns `True` when `sentry_sdk.init()` succeeds and `False` otherwise.

---

## DSN edge cases

| `SENTRY_DSN` value | Result | Log |
|--------------------|--------|-----|
| Not set, empty, or only spaces | `False` | `sentry_disabled reason=no_dsn` |
| Placeholder such as `your-dsn-here` | `False` | `sentry_dsn_invalid`, then `sentry_disabled` |
| Uppercase scheme such as `HTTPS://...` | `False` | Same as above. The prefix check is case-sensitive. |
| Only `https://` | `False` | Passes the prefix check, then `sentry_init_failed` |
| `http://...` | Accepted | Plain HTTP is allowed. |
| Spaces before or after a valid DSN | Accepted | Spaces are removed first. |

**Secrets in logs:** `sentry_dsn_invalid` logs the first 20 characters of the rejected value. If a real DSN is pasted without its scheme, part of its key can appear in the logs.

---

## Sample rate edge cases

The value is read by `_float_env()` in `config.py` and then passed to `_clamp_sample_rate()`.

| `SENTRY_TRACES_SAMPLE_RATE` value | Value used | Note |
|-----------------------------------|------------|------|
| Not set, empty, or not a number | `0.0` | No warning is logged. |
| Negative, such as `-0.5` | `0.0` | `_float_env()` returns the default, so no clamp warning is logged. |
| Above `1.0`, such as `5` or `inf` | `1.0` | `sentry_traces_sample_rate_clamped` |
| `nan` | `nan` | Passes both range checks unchanged, because comparisons with `nan` are false. |

---

## Package and startup edge cases

- **`sentry-sdk` is not installed:** it is not listed in `backend/requirements.txt`. With a valid DSN, the import fails, `sentry_init_failed` is logged and the function returns `False`. The application keeps running.
- **`sentry_sdk.init()` raises an error:** the error is caught, logged as `sentry_init_failed`, and the function returns `False`.
---

## Examples

```bash
# Sentry on, tracing 10% of requests
SENTRY_DSN=https://<key>@<host>/<project>
SENTRY_TRACES_SAMPLE_RATE=0.1

# Sentry off (the default): leave SENTRY_DSN unset

# Rate above 1.0 is clamped to 1.0 (traces every request)
SENTRY_TRACES_SAMPLE_RATE=5
```