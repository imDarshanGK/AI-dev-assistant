"""
QyverixAI — /metrics endpoint

Exposes the Prometheus exposition format for scraping. When
``METRICS_ENABLED=false`` the route returns 404 so that pure scrapers stay
quiet without raising errors.

An optional bearer token (``METRICS_AUTH_TOKEN``) can be required for scrape
requests. This is a small but useful hardening step when the endpoint is
reachable from outside the cluster.
"""

from __future__ import annotations

import hmac
import logging
import time

from fastapi import APIRouter, HTTPException, Request, Response, status

from ..observability import (
    METRICS_SCRAPE_DURATION_SECONDS,
    METRICS_SCRAPE_OPERATIONS_TOTAL,
    metrics_auth_token,
    metrics_enabled,
    render_metrics,
)

logger = logging.getLogger(__name__)
router = APIRouter()


def _record_metrics_scrape(
    scrape_status: str,
    duration_seconds: float,
    *,
    reason: str | None = None,
    payload_bytes: int | None = None,
) -> None:
    """Emit /metrics scrape metrics (respecting METRICS_ENABLED) and low-noise logs."""
    duration_ms = duration_seconds * 1000.0
    if scrape_status == "unauthorized":
        logger.warning(
            "metrics_scrape_rejected status=unauthorized reason=%s duration_ms=%.2f",
            reason or "unknown",
            duration_ms,
        )
    elif scrape_status == "error":
        logger.error(
            "metrics_scrape_failed status=error error_type=%s duration_ms=%.2f",
            reason or "unknown",
            duration_ms,
        )
    elif scrape_status == "disabled":
        logger.debug(
            "metrics_scrape_rejected status=disabled reason=metrics_disabled duration_ms=%.2f",
            duration_ms,
        )
    else:
        logger.debug(
            "metrics_scrape_completed status=ok payload_bytes=%d duration_ms=%.2f",
            payload_bytes or 0,
            duration_ms,
        )

    if metrics_enabled():
        METRICS_SCRAPE_OPERATIONS_TOTAL.labels(status=scrape_status).inc()
        METRICS_SCRAPE_DURATION_SECONDS.labels(status=scrape_status).observe(
            duration_seconds
        )


@router.get(
    "/metrics",
    include_in_schema=False,  # Operational endpoint; not part of the user-facing API.
)
async def metrics(request: Request) -> Response:
    started = time.perf_counter()
    if not metrics_enabled():
        _record_metrics_scrape("disabled", time.perf_counter() - started)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="metrics disabled"
        )

    required_token = metrics_auth_token()
    if required_token:
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            _record_metrics_scrape(
                "unauthorized",
                time.perf_counter() - started,
                reason="missing_bearer_token",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        provided = header.split(" ", 1)[1].strip()
        # Constant-time comparison; bytes so non-ASCII input cannot raise.
        if not hmac.compare_digest(provided.encode(), required_token.encode()):
            _record_metrics_scrape(
                "unauthorized",
                time.perf_counter() - started,
                reason="invalid_token",
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid metrics token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    try:
        payload, content_type = render_metrics()
    except Exception as exc:
        _record_metrics_scrape(
            "error",
            time.perf_counter() - started,
            reason=type(exc).__name__,
        )
        raise

    _record_metrics_scrape(
        "ok",
        time.perf_counter() - started,
        payload_bytes=len(payload),
    )
    return Response(content=payload, media_type=content_type)
