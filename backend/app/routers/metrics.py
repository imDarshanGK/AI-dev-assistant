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

from fastapi import APIRouter, HTTPException, Request, Response, status

from ..observability import metrics_auth_token, metrics_enabled, render_metrics

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get(
    "/metrics",
    include_in_schema=False,  # Operational endpoint; not part of the user-facing API.
)
async def metrics(request: Request) -> Response:
    if not metrics_enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="metrics disabled"
        )

    required_token = metrics_auth_token()
    if required_token:
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        provided = header.split(" ", 1)[1].strip()
        if not provided:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        # Constant-time comparison; bytes so non-ASCII input cannot raise.
        if not hmac.compare_digest(provided.encode(), required_token.encode()):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid metrics token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    try:
        payload, content_type = render_metrics()
    except TimeoutError:
        logger.warning("Timed out rendering Prometheus metrics")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="metrics collection timed out",
        ) from None
    except Exception:
        logger.exception("Failed to render Prometheus metrics")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="metrics temporarily unavailable",
        ) from None

    return Response(content=payload, media_type=content_type)
