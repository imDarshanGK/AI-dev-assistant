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

import asyncio
import logging
import sqlite3
import time
from collections.abc import Callable
from typing import TypeVar

from fastapi import APIRouter, Response, status
from sqlalchemy import text

from ..database import engine
from ..logging_config import get_effective_levels
from ..observability import (
    HEALTH_CHECK_DURATION_SECONDS,
    HEALTH_CHECK_OPERATIONS_TOTAL,
    metrics_enabled,
)
from ..schemas import LivenessResponse, ReadinessResponse
from ..services import database as history_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/healthz", tags=["System"])
_T = TypeVar("_T")


def _record_health_probe(
    probe: str,
    probe_status: str,
    duration_seconds: float,
    *,
    error_type: str | None = None,
    dependency: str = "database",
) -> None:
    """Emit health probe metrics (respecting METRICS_ENABLED) and low-noise logs."""
    duration_ms = duration_seconds * 1000.0
    if probe_status == "degraded":
        logger.warning(
            "health_probe_degraded probe=%s dependency=%s error_type=%s duration_ms=%.2f",
            probe,
            dependency,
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


def _observe_health_probe(probe: str, action: Callable[[], _T]) -> _T:
    """Run a probe action, record timing/metrics/logs on return, and propagate errors."""
    started = time.perf_counter()
    result = action()
    _record_health_probe(probe, "ok", time.perf_counter() - started)
    return result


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
    return _observe_health_probe("live", lambda: LivenessResponse(status="ok"))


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
    ok = False
    error: str | None = None
    try:
        # ``connect`` will respect the engine's pool timeout; we rely on that
        # plus the SELECT 1 to be the cheapest possible round-trip.
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        ok = True
    except Exception as exc:  # noqa: BLE001 — we genuinely want every failure mode.
        error = _sanitize_db_error(exc)
    return ok, error, (time.perf_counter() - start) * 1000.0


def _check_history_db() -> tuple[bool, str | None, float]:
    """Run SELECT 1 against the SQLite history store (HISTORY_DB_PATH).

    History is kept in a separate SQLite file from the main database, so the
    main check alone can report ready while history reads and writes fail.
    Returns ``(ok, error_message, elapsed_ms)`` like ``_check_database``.
    """
    start = time.perf_counter()
    try:
        conn = sqlite3.connect(history_db.DB_PATH, timeout=2.0)
        try:
            conn.execute("SELECT 1")
        finally:
            conn.close()
        return True, None, (time.perf_counter() - start) * 1000.0
    except Exception as exc:  # noqa: BLE001 — report every failure mode.
        return (
            False,
            _sanitize_db_error(exc),
            (time.perf_counter() - start) * 1000.0,
        )


# Upper bound on how long a single dependency check may take before readiness
# gives up on it. Probes run on a short interval, so a hung connection must fail
# the check quickly rather than stall the probe.
_CHECK_TIMEOUT_SECONDS = 2.0

CheckResult = tuple[bool, str | None, float]


async def _run_check(check: Callable[[], CheckResult]) -> CheckResult:
    """Run a blocking check in a worker thread, bounded by a timeout.

    The checks use blocking drivers (SQLAlchemy and sqlite3), so running them
    directly in the async handler would block the event loop while they wait.
    On timeout the worker thread is left to finish on its own; the probe reports
    the check as failed straight away.
    """
    start = time.perf_counter()
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(check), timeout=_CHECK_TIMEOUT_SECONDS
        )
    except TimeoutError:
        return (
            False,
            f"TimeoutError: check did not finish within {_CHECK_TIMEOUT_SECONDS:g}s",
            (time.perf_counter() - start) * 1000.0,
        )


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
    # Run both checks concurrently so the probe takes as long as the slowest
    # check rather than the sum of all of them.
    (db_ok, db_error, db_elapsed_ms), (
        history_ok,
        history_error,
        history_elapsed_ms,
    ) = await asyncio.gather(_run_check(_check_database), _run_check(_check_history_db))

    checks = {
        "database": {
            "ok": db_ok,
            "elapsed_ms": round(db_elapsed_ms, 2),
            **({"error": db_error} if db_error else {}),
        },
        "history_db": {
            "ok": history_ok,
            "elapsed_ms": round(history_elapsed_ms, 2),
            **({"error": history_error} if history_error else {}),
        },
    }

    overall_ok = all(check["ok"] for check in checks.values())
    probe_status = "ok" if overall_ok else "degraded"
    error_type: str | None = None
    failed = next(
        (name for name, check in checks.items() if not check["ok"]), "database"
    )
    if not overall_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        failed_error = checks[failed].get("error")
        error_type = (
            failed_error.split(":", 1)[0].strip()
            if isinstance(failed_error, str) and ":" in failed_error
            else f"{failed}_check_failed"
        )

    _record_health_probe(
        "ready",
        probe_status,
        time.perf_counter() - started,
        error_type=error_type,
        dependency=failed,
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
    return _observe_health_probe("log_levels", get_effective_levels)
