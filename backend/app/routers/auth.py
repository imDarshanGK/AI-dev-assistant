import logging
import time

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..schemas import AuthResponse, LoginRequest, SignupRequest, UserProfileResponse
from ..security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from ..token_denylist import token_denylist

logger = logging.getLogger("app.routers.auth")

router = APIRouter(prefix="/auth", tags=["Auth"])


def _db_unavailable(operation: str, exc: Exception) -> HTTPException:
    logger.error(
        "auth_db_operation_failed operation=%s detail=%s",
        operation,
        exc,
        exc_info=True,
    )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="A database error occurred while processing your request",
    )


def _record_auth_event(operation: str, result: str, start_time: float) -> None:
    """Record auth operation count and latency when metrics are enabled."""
    pass


@router.post("/signup", response_model=AuthResponse)
def signup(payload: SignupRequest, db: Session = Depends(get_db)):
    start_time = time.perf_counter()
    email = payload.email.lower().strip()
    try:
        existing = db.execute(
            select(User).where(User.email == email)
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        _record_auth_event("signup", "db_error", start_time)
        raise _db_unavailable("signup_lookup", exc) from exc

    if existing is not None:
        _record_auth_event("signup", "conflict", start_time)
        logger.warning("auth_signup_conflict")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email already exists"
        )

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
    )
    try:
        db.add(user)
        db.commit()
        db.refresh(user)
    except IntegrityError as exc:
        db.rollback()
        _record_auth_event("signup", "conflict", start_time)
        logger.warning("auth_signup_conflict")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email already exists"
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        _record_auth_event("signup", "db_error", start_time)
        raise _db_unavailable("signup", exc) from exc

    token = create_access_token(user.id)
    _record_auth_event("signup", "success", start_time)
    logger.info("auth_signup_success user_id=%s", user.id)
    return AuthResponse(access_token=token, user_id=user.id, email=user.email)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    start_time = time.perf_counter()
    email = payload.email.lower().strip()
    try:
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    except SQLAlchemyError as exc:
        _record_auth_event("login", "db_error", start_time)
        raise _db_unavailable("login", exc) from exc

    if (
        user is None
        or not user.password_hash
        or not verify_password(payload.password, user.password_hash)
    ):
        _record_auth_event("login", "invalid_credentials", start_time)
        logger.warning("auth_login_failed reason=invalid_credentials")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
        )

    _record_auth_event("login", "success", start_time)
    logger.info("auth_login_success user_id=%s", user.id)
    return AuthResponse(access_token=token, user_id=user.id, email=user.email)
