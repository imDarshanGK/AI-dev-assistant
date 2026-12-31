"""Rest endpoint for weekly digest subscription management."""

from __future__ import annotations

import logging
import re
import time
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import DigestSubscription
from ..observability import (
    SUBSCRIBE_OPERATION_DURATION_SECONDS,
    SUBSCRIBE_ATTEMPTS_TOTAL,
    UNSUBSCRIBE_GET_ATTEMPTS_TOTAL,
    UNSUBSCRIBE_POST_ATTEMPTS_TOTAL,
)
from ..schemas import SubscribeRequest, SubscribeResponse, UnsubscribeRequest
from ..services.email_service import _generate_token

logger = logging.getLogger("app.routers.subscribe")

router = APIRouter(tags=["subscribe"])

_MAX_EMAIL_LEN = 254
_MAX_TOKEN_LEN = 128
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(email: str | None) -> str:
    """Validate and normalize an email address, raising 422 on invalid input."""
    if not isinstance(email, str):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="email must be a string",
        )
    cleaned = email.strip().lower()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="email must not be empty",
        )
    if len(cleaned) > _MAX_EMAIL_LEN:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"email exceeds maximum length of {_MAX_EMAIL_LEN} characters",
        )
    if not _EMAIL_RE.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="email must be a valid email address",
        )
    return cleaned


def _validate_token(token: str | None) -> str:
    """Validate and trim an unsubscribe token, raising 422 on invalid input."""
    if not isinstance(token, str):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="token must be a string",
        )
    cleaned = token.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="token must not be empty",
        )
    if len(cleaned) > _MAX_TOKEN_LEN:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"token exceeds maximum length of {_MAX_TOKEN_LEN} characters",
        )
    return cleaned


def _process_unsubscribe(
    db: Session,
    email: str,
    token: str,
    attempt_counter,
    metric_operation: str,
) -> str | None:
    """Helper function to handle the shared database logic for unsubscribing."""
    start = time.perf_counter()
    result = "error"
    operation = "lookup"

    try:
        clean_email = _validate_email(email)
        clean_token = _validate_token(token)
        sub = (
            db.query(DigestSubscription)
            .filter(
                DigestSubscription.email == clean_email,
                DigestSubscription.is_active.is_(True),
            )
            .first()
        )

        if not sub:
            result = "not_found"
            attempt_counter.labels(result="not_found").inc()
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.info(
                "unsubscribe_not_found",
                extra={
                    "operation": metric_operation,
                    "result": result,
                    "duration_ms": duration_ms,
                },
            )
            return "not_found"

        if sub.unsubscribe_token != clean_token:
            result = "invalid_token"
            attempt_counter.labels(result="invalid_token").inc()
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.warning(
                "unsubscribe_invalid_token",
                extra={
                    "operation": metric_operation,
                    "result": result,
                    "duration_ms": duration_ms,
                },
            )
            return "invalid_token"

        sub.is_active = False
        operation = "commit"
        db.commit()
        result = "success"

    except SQLAlchemyError as exc:
        db.rollback()
        result = "error"
        attempt_counter.labels(result="db_error").inc()
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.error(
            "subscribe_unsubscribe_db_operation_failed operation=%s",
            operation,
            exc_info=True,
            extra={
                "operation": metric_operation,
                "result": result,
                "duration_ms": duration_ms,
            },
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A database error occurred while processing your request",
        ) from exc
    finally:
        SUBSCRIBE_OPERATION_DURATION_SECONDS.labels(
            operation=metric_operation,
            result=result,
        ).observe(time.perf_counter() - start)

    attempt_counter.labels(result="success").inc()
    duration_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "unsubscribe_succeeded",
        extra={
            "operation": metric_operation,
            "result": result,
            "duration_ms": duration_ms,
        },
    )
    return None


@router.post("/", response_model=SubscribeResponse)
def subscribe(body: SubscribeRequest, db: Session = Depends(get_db)):
    """Subscribe an email address to the weekly digest."""
    start = time.perf_counter()
    result = "error"
    operation = "lookup"
    try:
        email = _validate_email(body.email)
        existing = (
            db.query(DigestSubscription)
            .filter(DigestSubscription.email == email)
            .first()
        )

        if existing:
            if existing.is_active:
                result = "duplicate"
                SUBSCRIBE_ATTEMPTS_TOTAL.labels(result="duplicate").inc()
                duration_ms = round((time.perf_counter() - start) * 1000, 2)
                logger.info(
                    "subscribe_duplicate",
                    extra={
                        "operation": "subscribe",
                        "result": result,
                        "duration_ms": duration_ms,
                    },
                )
                raise HTTPException(
                    status_code=409,
                    detail="This email is already subscribed to the weekly digest.",
                )
            existing.is_active = True
            existing.unsubscribe_token = _generate_token()
            operation = "commit"
            db.commit()
            result = "reactivated"
            SUBSCRIBE_ATTEMPTS_TOTAL.labels(result="reactivated").inc()
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            logger.info(
                "subscribe_reactivated",
                extra={
                    "operation": "subscribe",
                    "result": result,
                    "duration_ms": duration_ms,
                },
            )
            return SubscribeResponse(
                message="Subscription re-activated. Welcome back!",
                email=email,
            )

        sub = DigestSubscription(
            email=email,
            is_active=True,
            unsubscribe_token=_generate_token(),
        )
        db.add(sub)
        operation = "commit"
        db.commit()
        result = "success"
        SUBSCRIBE_ATTEMPTS_TOTAL.labels(result="success").inc()
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.info(
            "subscribe_succeeded",
            extra={
                "operation": "subscribe",
                "result": result,
                "duration_ms": duration_ms,
            },
        )
        return SubscribeResponse(
            message="You're subscribed! You'll receive your first digest next Sunday.",
            email=email,
        )
    except SQLAlchemyError as exc:
        db.rollback()
        result = "error"
        SUBSCRIBE_ATTEMPTS_TOTAL.labels(result="db_error").inc()
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.error(
            "subscribe_db_operation_failed operation=%s",
            operation,
            exc_info=True,
            extra={
                "operation": "subscribe",
                "result": result,
                "duration_ms": duration_ms,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A database error occurred while processing your request",
        ) from exc
    finally:
        SUBSCRIBE_OPERATION_DURATION_SECONDS.labels(
            operation="subscribe",
            result=result,
        ).observe(time.perf_counter() - start)


@router.post("/unsubscribe")
def unsubscribe(body: UnsubscribeRequest, db: Session = Depends(get_db)):
    """Unsubscribe an email address from the weekly digest."""
    clean_email = _validate_email(body.email)
    clean_token = _validate_token(body.token)
    error = _process_unsubscribe(
        db,
        clean_email,
        clean_token,
        UNSUBSCRIBE_POST_ATTEMPTS_TOTAL,
        "unsubscribe_post",
    )

    if error == "not_found":
        raise HTTPException(
            status_code=404, detail="Subscription not found or already inactive."
        )
    if error == "invalid_token":
        raise HTTPException(status_code=403, detail="Invalid unsubscribe token.")

    return {
        "message": "You've been unsubscribed from the weekly digest.",
        "email": clean_email,
    }


@router.get("/unsubscribe")
def unsubscribe_via_get(
    email: str = Query(...),
    token: str = Query(...),
    db: Session = Depends(get_db),
):
    """GET-based unsubscribe for one-click links in email."""
    clean_email = _validate_email(email)
    clean_token = _validate_token(token)
    error = _process_unsubscribe(
        db, clean_email, clean_token, UNSUBSCRIBE_GET_ATTEMPTS_TOTAL, "unsubscribe_get"
    )

    if error == "not_found":
        return {"message": "Subscription not found or already inactive."}
    if error == "invalid_token":
        return {"message": "Invalid unsubscribe link."}

    return {"message": "You've been unsubscribed from the weekly digest."}
