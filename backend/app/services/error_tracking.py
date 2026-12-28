import logging

from ..config import settings
from ..observability import (
    ERROR_TRACKING_INIT_TOTAL,
    ERROR_TRACKING_RATE_CLAMPS_TOTAL,
    metrics_enabled,
)

logger = logging.getLogger("ai_assistant.api")

_VALID_DSN_PREFIXES = ("https://", "http://")
_MIN_SAMPLE_RATE = 0.0
_MAX_SAMPLE_RATE = 1.0


def _increment_metric(counter, **labels: str) -> None:
    """Increment a Prometheus counter when metrics are enabled."""
    if metrics_enabled():
        counter.labels(**labels).inc()


def _record_init_outcome(outcome: str) -> None:
    """Increment error-tracking initialization counter when metrics are enabled."""
    _increment_metric(ERROR_TRACKING_INIT_TOTAL, outcome=outcome)


def _record_rate_clamp(bound: str) -> None:
    """Increment sample-rate clamp counter when metrics are enabled."""
    _increment_metric(ERROR_TRACKING_RATE_CLAMPS_TOTAL, bound=bound)


def _normalize_dsn(dsn: str | None) -> str | None:
    """Return a stripped non-empty DSN string, or None when absent/blank."""
    if not isinstance(dsn, str):
        return None
    stripped = dsn.strip()
    return stripped or None


def _classify_init_error(exc: Exception) -> str:
    """Map an initialization exception to a stable, non-leaking reason label."""
    if isinstance(exc, (ImportError, ModuleNotFoundError)):
        return "sdk_unavailable"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ValueError):
        return "invalid_config"
    if isinstance(exc, (ConnectionError, OSError)):
        return "provider_unreachable"
    return "unexpected_error"


def _validate_dsn(dsn: str | None) -> str | None:
    """Return the DSN if it looks valid, otherwise None.

    Rejects None, empty strings, and values that don't start with
    a recognised scheme — catching the most common misconfiguration
    where a placeholder like 'your-dsn-here' is left in .env.
    """
    stripped = _normalize_dsn(dsn)
    if not stripped:
        return None
    if not any(stripped.startswith(prefix) for prefix in _VALID_DSN_PREFIXES):
        logger.warning(
            "sentry_dsn_invalid reason=unrecognised_scheme dsn_prefix=%s",
            stripped[:20],
        )
        return None
    return stripped


def _apply_rate_clamp(original: float, clamped: float, bound: str) -> float:
    """Log a warning, record the clamp metric, and return the clamped rate."""
    logger.warning(
        "sentry_traces_sample_rate_clamped original=%.4f clamped=%.4f",
        original,
        clamped,
    )
    _record_rate_clamp(bound)
    return clamped


def _clamp_sample_rate(rate: float) -> float:
    """Clamp traces_sample_rate to the valid [0.0, 1.0] range.

    sentry_sdk raises ValueError for values outside this range, so we
    clamp proactively and log a warning so misconfiguration is visible.
    """
    if rate < _MIN_SAMPLE_RATE:
        return _apply_rate_clamp(rate, _MIN_SAMPLE_RATE, "min")
    if rate > _MAX_SAMPLE_RATE:
        return _apply_rate_clamp(rate, _MAX_SAMPLE_RATE, "max")
    return rate


def init_error_tracking() -> bool:
    """Initialise Sentry error tracking if a valid DSN is configured.

    Returns True if Sentry was successfully initialised, False otherwise.

    Validation applied before calling sentry_sdk.init():
        - DSN must be a non-empty string starting with https:// or http://.
          Placeholder values or empty strings are rejected gracefully.
        - traces_sample_rate is clamped to [0.0, 1.0] to prevent
          sentry_sdk from raising ValueError on out-of-range values.

    If sentry_sdk is not installed or init() raises any exception, the
    failure is classified and logged safely without exposing internal
    exception details, and False is returned so the rest of the
    application continues normally.
    """
    raw_dsn = settings.sentry_dsn
    dsn = _validate_dsn(raw_dsn)

    if not dsn:
        outcome = "invalid_dsn" if _normalize_dsn(raw_dsn) else "disabled"
        _record_init_outcome(outcome)
        if outcome == "disabled":
            logger.info("sentry_disabled reason=no_dsn")
        return False

    sample_rate = _clamp_sample_rate(settings.sentry_traces_sample_rate)

    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=dsn,
            traces_sample_rate=sample_rate,
        )
        _record_init_outcome("enabled")
        logger.info("sentry_enabled traces_sample_rate=%.4f", sample_rate)
        return True
    except Exception as exc:
        reason = _classify_init_error(exc)
        _record_init_outcome("failed")
        logger.warning(
            "sentry_init_failed reason=%s error_type=%s",
            reason,
            type(exc).__name__,
        )
        return False
