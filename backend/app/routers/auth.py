import logging
import time

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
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

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Auth"])


def _record_auth_event(operation: str, result: str, start_time: float) -> None:
    """Record auth operation count and latency when metrics are enabled."""
    if not metrics_enabled():
        return
    duration = max(0.0, time.perf_counter() - start_time)
    AUTH_OPERATION_DURATION_SECONDS.labels(operation=operation).observe(duration)
    AUTH_OPERATIONS_TOTAL.labels(operation=operation, result=result).inc()


@router.post("/signup", response_model=AuthResponse)
def signup(payload: SignupRequest, db: Session = Depends(get_db)):
    start_time = time.perf_counter()
    existing = db.execute(
        select(User).where(User.email == payload.email.lower().strip())
    ).scalar_one_or_none()
    if existing is not None:
        _record_auth_event("signup", "conflict", start_time)
        logger.warning("auth_signup_conflict")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email already exists"
        )

    user = User(
        email=payload.email.lower().strip(),
        password_hash=hash_password(payload.password),
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id)
    _record_auth_event("signup", "success", start_time)
    logger.info("auth_signup_success user_id=%s", user.id)
    return AuthResponse(access_token=token, user_id=user.id, email=user.email)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    start_time = time.perf_counter()
    user = db.execute(
        select(User).where(User.email == payload.email.lower().strip())
    ).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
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
    own expiry, so any later replay of the same token is rejected with 401. The
    ``get_current_user`` dependency guarantees the token is valid here, so
    decoding it again cannot fail.
    """
    start_time = time.perf_counter()
    claims = decode_token(credentials.credentials)
    jti = claims.get("jti")
    if jti:
        expires_at = float(claims.get("exp", time.time()))
        token_denylist.revoke(jti, expires_at)
    result = "revoked" if jti else "no_jti"
    _record_auth_event("logout", result, start_time)
    logger.info("auth_logout user_id=%s revoked=%s", current_user.id, bool(jti))
    return MessageResponse(message="Logged out; token revoked.")
