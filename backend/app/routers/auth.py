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
    email = payload.email.lower().strip()
    try:
        existing = db.execute(
            select(User).where(User.email == email)
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise _db_unavailable("signup_lookup", exc) from exc

    if existing is not None:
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
        logger.warning("auth_signup_conflict")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email already exists"
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable("signup", exc) from exc

    token = create_access_token(user.id)
    return AuthResponse(access_token=token, user_id=user.id, email=user.email)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    try:
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise _db_unavailable("login", exc) from exc

    if (
        user is None
        or not user.password_hash
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials"
        )

    if getattr(user, "deletion_status", "active") == "pending_deletion":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is pending deletion",
        )

    token = create_access_token(user.id)
    return AuthResponse(access_token=token, user_id=user.id, email=user.email)


@router.get("/me", response_model=UserProfileResponse)
def me(current_user: User = Depends(get_current_user)):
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
    try:
        claims = decode_token(credentials.credentials)
    except (jwt.PyJWTError, AttributeError) as exc:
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
    return MessageResponse(message="Logged out; token revoked.")
