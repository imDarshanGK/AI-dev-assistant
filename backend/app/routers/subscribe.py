"""Rest endpoint for weekly digest subscription management."""

from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import DigestSubscription
from ..observability import (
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
    db: Session, email: str, token: str, attempt_counter
) -> str | None:
    """Helper function to handle the shared database logic for unsubscribing."""
    clean_email = _validate_email(email)
    clean_token = _validate_token(token)
    operation = "lookup"

    try:
        sub = (
            db.query(DigestSubscription)
            .filter(
                DigestSubscription.email == clean_email,
                DigestSubscription.is_active.is_(True),
            )
            .first()
        )

        if not sub:
            attempt_counter.labels(result="not_found").inc()
            return "not_found"

        if sub.unsubscribe_token != clean_token:
            attempt_counter.labels(result="invalid_token").inc()
            return "invalid_token"

        sub.is_active = False
        operation = "commit"
        db.commit()

    except SQLAlchemyError as exc:
        db.rollback()
        attempt_counter.labels(result="db_error").inc()

        logger.error(
            "subscribe_unsubscribe_db_operation_failed operation=%s",
            operation,
            exc_info=True,
        )

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A database error occurred while processing your request",
        ) from exc

    attempt_counter.labels(result="success").inc()
    return None


@router.post("/", response_model=SubscribeResponse)
def subscribe(body: SubscribeRequest, db: Session = Depends(get_db)):
    """Subscribe an email address to the weekly digest."""
    email = _validate_email(body.email)

    existing = (
        db.query(DigestSubscription).filter(DigestSubscription.email == email).first()
    )

    if existing:
        if existing.is_active:
            SUBSCRIBE_ATTEMPTS_TOTAL.labels(result="duplicate").inc()
            raise HTTPException(
                status_code=409,
                detail="This email is already subscribed to the weekly digest.",
            )
        existing.is_active = True
        existing.unsubscribe_token = _generate_token()
        db.commit()
        SUBSCRIBE_ATTEMPTS_TOTAL.labels(result="reactivated").inc()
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
    db.commit()
    SUBSCRIBE_ATTEMPTS_TOTAL.labels(result="success").inc()
    return SubscribeResponse(
        message="You're subscribed! You'll receive your first digest next Sunday.",
        email=email,
    )


@router.post("/unsubscribe")
def unsubscribe(body: UnsubscribeRequest, db: Session = Depends(get_db)):
    """Unsubscribe an email address from the weekly digest."""
    clean_email = _validate_email(body.email)
    clean_token = _validate_token(body.token)
    error = _process_unsubscribe(
        db, clean_email, clean_token, UNSUBSCRIBE_POST_ATTEMPTS_TOTAL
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
        db, clean_email, clean_token, UNSUBSCRIBE_GET_ATTEMPTS_TOTAL
    )

    if error == "not_found":
        return {"message": "Subscription not found or already inactive."}
    if error == "invalid_token":
        return {"message": "Invalid unsubscribe link."}

    return {"message": "You've been unsubscribed from the weekly digest."}
