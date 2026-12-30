"""
QyverixAI — Liveness and readiness probes

Two probes are exposed under ``/healthz/``:

* ``/healthz/live`` — A *liveness* probe. Returns 200 as long as the Python
  process can answer HTTP requests. It performs **no** external dependency
  checks. Kubernetes restarts the container if this fails repeatedly, so it
  must never depend on resources whose unavailability is recoverable without
  a restart.

* ``/healthz/ready`` — A *readiness* probe. Verifies the application can
  actually serve user traffic by checking critical dependencies (right now:
  the database). Returns 503 with a per-dependency status payload when any
  check fails, otherwise 200. Kubernetes removes the pod from service load
  balancers when this fails but does **not** restart the container, which is
  the correct behaviour for transient backend hiccups.

The existing ``/health`` and ``/ping`` endpoints in ``main.py`` are left
unchanged for backward compatibility with anything already pointing at them.
"""

from __future__ import annotations

import logging
import time

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import text

from ..database import engine
from ..logging_config import get_effective_levels
from ..observability import (
    HEALTH_CHECK_DURATION_SECONDS,
    HEALTH_CHECK_OPERATIONS_TOTAL,
    metrics_enabled,
)
from ..schemas import LivenessResponse, ReadinessResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/healthz", tags=["System"])
logger = logging.getLogger(__name__)


def _record_health_probe(
    probe: str,
    probe_status: str,
    duration_seconds: float,
    *,
    error_type: str | None = None,
) -> None:
    """Emit health probe metrics (respecting METRICS_ENABLED) and low-noise logs."""
    duration_ms = duration_seconds * 1000.0
    if probe_status == "degraded":
        logger.warning(
            "health_probe_degraded probe=%s dependency=database error_type=%s duration_ms=%.2f",
            probe,
            error_type or "unknown",
            duration_ms,
        )
    else:
        logger.debug(
            "health_probe_completed probe=%s status=%s duration_ms=%.2f",
            probe,
            probe_status,
            duration_ms,
        )

    if metrics_enabled():
        HEALTH_CHECK_OPERATIONS_TOTAL.labels(probe=probe, status=probe_status).inc()
        HEALTH_CHECK_DURATION_SECONDS.labels(probe=probe).observe(duration_seconds)


# ── Liveness ──────────────────────────────────────────────────────────────────
@router.get(
    "/live",
    response_model=LivenessResponse,
    summary="Liveness probe",
    description=(
        "Returns 200 when the process is up. Intended for the Kubernetes "
        "livenessProbe — does NOT check external dependencies."
    ),
)
async def liveness() -> LivenessResponse:
    started = time.perf_counter()
    payload = LivenessResponse(status="ok")
    _record_health_probe("live", "ok", time.perf_counter() - started)
    return payload


# ── Readiness ─────────────────────────────────────────────────────────────────
# Readiness is typically scraped by an unauthenticated Kubernetes probe, so the
# raw exception text from a failed check must never reach the response body
# unbounded: driver errors can embed a full DSN (credentials included), a
# multi-line traceback, or arbitrarily large messages. Cap what we surface.
_MAX_DB_ERROR_LENGTH = 200


def _sanitize_db_error(exc: Exception) -> str:
    """Reduce an arbitrary DB exception to a short, single-line summary.

    Only the exception type and the first line of its message are kept, and
    the result is capped to ``_MAX_DB_ERROR_LENGTH`` characters, so neither a
    multi-line traceback nor an oversized/credential-bearing message can leak
    into the readiness payload.
    """
    message = str(exc).strip().splitlines()[0] if str(exc).strip() else "no detail"
    summary = f"{type(exc).__name__}: {message}"
    if len(summary) > _MAX_DB_ERROR_LENGTH:
        summary = summary[: _MAX_DB_ERROR_LENGTH - 1] + "…"
    return summary


def _check_database(timeout_seconds: float = 2.0) -> tuple[bool, str | None, float]:
    """Run a trivial SELECT 1 against the configured database.

    Returns ``(ok, error_message, elapsed_ms)``. Any exception is caught and
    returned as a failed check so the readiness handler can report it cleanly
    without itself 500'ing.
    """
    start = time.perf_counter()
    try:
        # ``connect`` will respect the engine's pool timeout; we rely on that
        # plus the SELECT 1 to be the cheapest possible round-trip.
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, None, (time.perf_counter() - start) * 1000.0
    except TimeoutError as exc:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        summary = _sanitize_db_error(exc)
        logger.warning(
            "health_db_check_timeout elapsed_ms=%.2f error=%s",
            elapsed_ms,
            summary,
        )
        return (False, summary, elapsed_ms)
    except Exception as exc:  # noqa: BLE001 — we genuinely want every failure mode.
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        summary = _sanitize_db_error(exc)
        logger.warning(
            "health_db_check_failed elapsed_ms=%.2f error=%s",
            elapsed_ms,
            summary,
        )
        return (False, summary, elapsed_ms)


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    summary="Readiness probe",
    description=(
        "Returns 200 only when all critical dependencies (database, etc.) are "
        "reachable. Returns 503 with a per-check breakdown otherwise. "
        "Intended for the Kubernetes readinessProbe."
    ),
    responses={
        503: {
            "description": "One or more dependency checks failed.",
            "model": ReadinessResponse,
        },
    },
)
async def readiness(response: Response) -> ReadinessResponse:
    started = time.perf_counter()
    db_ok, db_error, db_elapsed_ms = _check_database()

    checks = {
        "database": {
            "ok": db_ok,
            "elapsed_ms": round(db_elapsed_ms, 2),
            **({"error": db_error} if db_error else {}),
        }
    }

    overall_ok = all(check["ok"] for check in checks.values())
    probe_status = "ok" if overall_ok else "degraded"
    error_type: str | None = None
    if not overall_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        error_type = (
            db_error.split(":", 1)[0].strip()
            if isinstance(db_error, str) and ":" in db_error
            else "database_check_failed"
        )

    _record_health_probe(
        "ready",
        probe_status,
        time.perf_counter() - started,
        error_type=error_type,
    )

    return ReadinessResponse(
        status=probe_status,
        checks=checks,
    )


# ── Logging diagnostics ───────────────────────────────────────────────────────
@router.get(
    "/log-levels",
    summary="Effective logging levels per component",
    description=(
        "Returns the currently active log level for each known backend "
        "component. Useful to confirm LOG_LEVEL / LOG_LEVEL_<COMPONENT> "
        "environment variables took effect after a deploy or restart. "
        "Logging levels are read at process startup — changing the level "
        "for a running process requires a restart, since Python's logging "
        "module is configured once via dictConfig in this app."
    ),
    include_in_schema=False,
)
async def log_levels() -> dict[str, str]:
    started = time.perf_counter()
        try:
            levels = get_effective_levels()
        except Exception as exc:
            _record_health_probe("log_levels", "error", time.perf_counter() - started)
            logger.exception("health_log_levels_failed error_type=%s", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to retrieve logging levels",
            ) from exc
        _record_health_probe("log_levels", "ok", time.perf_counter() - started)
        return levels
