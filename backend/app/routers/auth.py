import logging
import time

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..observability import (
    AUTH_OPERATION_DURATION_SECONDS,
    AUTH_OPERATIONS_TOTAL,
    metrics_enabled,
)
from ..schemas import (
    AuthResponse,
    LoginRequest,
    MessageResponse,
    SignupRequest,
    UserProfileResponse,
)
from ..security import (
    bearer_scheme,
    create_access_token,
    decode_token,
    get_current_user,
    hash_password,
    verify_password,
)
from ..token_denylist import token_denylist

logger = logging.getLogger("app.routers.auth")

router = APIRouter(prefix="/auth", tags=["Auth"])


def _record_auth_event(operation: str, result: str, start_time: float) -> None:
    """Record auth operation count and latency when metrics are enabled."""
    if not metrics_enabled():
        return
    duration = max(0.0, time.perf_counter() - start_time)
    AUTH_OPERATION_DURATION_SECONDS.labels(operation=operation).observe(duration)
    AUTH_OPERATIONS_TOTAL.labels(operation=operation, result=result).inc()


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

    if getattr(user, "deletion_status", "active") == "pending_deletion":
        _record_auth_event("login", "pending_deletion", start_time)
        logger.warning("auth_login_failed reason=pending_deletion user_id=%s", user.id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is pending deletion",
        )

    token = create_access_token(user.id)
    _record_auth_event("login", "success", start_time)
    logger.info("auth_login_success user_id=%s", user.id)
    return AuthResponse(access_token=token, user_id=user.id, email=user.email)


@router.get("/me", response_model=UserProfileResponse)
def me(current_user: User = Depends(get_current_user)):
    start_time = time.perf_counter()
    _record_auth_event("me", "success", start_time)
    return UserProfileResponse(user_id=current_user.id, email=current_user.email)


@router.post("/logout", response_model=MessageResponse)
def logout(
    current_user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
):
    """Revoke the caller's current access token.

    The token's ``jti`` is added to the server-side denylist until the token's
    own expiry, so any later replay of the same token is rejected with 401.
    """
    start_time = time.perf_counter()
    try:
        claims = decode_token(credentials.credentials)
    except (jwt.PyJWTError, AttributeError) as exc:
        _record_auth_event("logout", "invalid_token", start_time)
        logger.warning("auth_logout_failed reason=invalid_token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token"
        ) from exc

    jti = claims.get("jti")
    if jti:
        try:
            expires_at = float(claims.get("exp", time.time()))
        except (TypeError, ValueError):
            expires_at = time.time()
        token_denylist.revoke(jti, expires_at)
    result = "revoked" if jti else "no_jti"
    _record_auth_event("logout", result, start_time)
    logger.info("auth_logout user_id=%s revoked=%s", current_user.id, bool(jti))
    return MessageResponse(message="Logged out; token revoked.")
