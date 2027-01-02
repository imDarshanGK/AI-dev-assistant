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

_BEARER_HEADERS = {"WWW-Authenticate": "Bearer"}


def _verify_metrics_auth(request: Request, required_token: str) -> None:
    """Validate optional bearer token for /metrics without leaking secrets."""
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        logger.warning("metrics_auth_rejected reason=missing_bearer_token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing bearer token",
            headers=_BEARER_HEADERS,
        )

    provided = header.split(" ", 1)[1].strip()
    try:
        # Constant-time comparison; explicit UTF-8 rejects surrogate/malformed inputs.
        is_valid = hmac.compare_digest(
            provided.encode("utf-8"),
            required_token.encode("utf-8"),
        )
    except UnicodeError:
        logger.warning("metrics_auth_rejected reason=invalid_encoding")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid metrics token",
            headers=_BEARER_HEADERS,
        ) from None

    if not is_valid:
        logger.warning("metrics_auth_rejected reason=invalid_token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid metrics token",
            headers=_BEARER_HEADERS,
        )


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
        _verify_metrics_auth(request, required_token)

    try:
        rendered = render_metrics()
    except TimeoutError as exc:
        logger.error(
            "metrics_collection_timed_out error_type=%s",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Metrics collection timed out.",
        ) from exc
    except (OSError, ValueError) as exc:
        logger.error(
            "metrics_storage_unavailable error_type=%s",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Metrics storage is temporarily unavailable.",
        ) from exc
    except Exception as exc:
        logger.error(
            "metrics_collection_failed error_type=%s",
            type(exc).__name__,
            exc_info=True,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to collect metrics.",
        ) from exc

    if not isinstance(rendered, tuple) or len(rendered) != 2:
        logger.error(
            "metrics_invalid_response_shape result_type=%s",
            type(rendered).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to collect metrics.",
        )

    payload, content_type = rendered
    if (
        not isinstance(payload, (bytes, str))
        or not isinstance(content_type, str)
        or not content_type.strip()
    ):
        logger.error(
            "metrics_invalid_response_shape payload_type=%s content_type=%s",
            type(payload).__name__,
            type(content_type).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to collect metrics.",
        )

    return Response(content=payload, media_type=content_type)
