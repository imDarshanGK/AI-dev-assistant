import json
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..database import Base, get_db
from ..models import SharedSnippet, User
from ..schemas import ShareCreateRequest, ShareRecord
from ..security import get_current_user
from ..services.audit import record_audit

logger = logging.getLogger("app.routers.share")

router = APIRouter(prefix="/share", tags=["Share"])

SHARE_EXPIRY = timedelta(days=7)


def _db_unavailable(operation: str, exc: Exception) -> HTTPException:
    logger.error(
        "share_db_operation_failed operation=%s detail=%s",
        operation,
        exc,
        exc_info=True,
    )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="A database error occurred while processing your request",
    )


def _parse_result_json(raw: str, *, token: str) -> dict:
    try:
        parsed = json.loads(raw)
    except (ValueError, TypeError) as exc:
        logger.warning(
            "share_payload_corrupted token_prefix=%s error_type=%s",
            token[:6],
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored share payload is corrupted",
        ) from exc

    if not isinstance(parsed, dict):
        logger.warning(
            "share_payload_unexpected_type token_prefix=%s type=%s",
            token[:6],
            type(parsed).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored share payload is corrupted",
        )

    return parsed


def _parse_created_at(value) -> datetime | None:
    """Parse a share timestamp, including legacy string formats."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            try:
                value = datetime.strptime(value, "%Y-%m-%d %H:%M:%S.%f")
            except ValueError:
                return None

    if not isinstance(value, datetime):
        return None

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value


def _is_share_expired(created_at: datetime) -> bool:
    """Return whether a share is older than the configured expiry period."""
    return created_at < datetime.now(timezone.utc) - SHARE_EXPIRY


def _build_share_record(
    token: str,
    user_id: int | None,
    code: str,
    result_json: str,
    created_at: datetime,
) -> ShareRecord:
    """Build the public response consistently for ORM and raw-SQL records."""
    return ShareRecord(
        id=token,
        user_id=user_id,
        action="share",
        code=code,
        result=_parse_result_json(result_json, token=token),
        created_at=created_at.isoformat(),
    )


def _raise_share_not_found() -> None:
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="Shared result not found or expired",
    )


@router.post("/", response_model=ShareRecord)
def create_share(
    payload: ShareCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        serialized_result = json.dumps(payload.result)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail="Share result must be valid JSON",
        ) from exc

    try:
        Base.metadata.create_all(bind=db.get_bind())

        token = ""
        for _ in range(5):
            candidate = secrets.token_urlsafe(8)
            exists = db.execute(
                select(SharedSnippet).where(SharedSnippet.token == candidate)
            ).scalar_one_or_none()
            if exists is None:
                token = candidate
                break
    except SQLAlchemyError as exc:
        raise _db_unavailable("create_share_lookup", exc) from exc

    if not token:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Could not create share token",
        )

    record = SharedSnippet(
        token=token,
        user_id=current_user.id,
        code=payload.code,
        result_json=serialized_result,
    )

    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable("create_share", exc) from exc

    return ShareRecord(
        id=record.token,
        user_id=record.user_id,
        action=payload.action,
        code=record.code,
        result=_parse_result_json(record.result_json, token=record.token),
        created_at=record.created_at.isoformat(),
    )


@router.get("/{token}", response_model=ShareRecord)
def get_share(token: str, db: Session = Depends(get_db)):
    try:
        Base.metadata.create_all(bind=db.get_bind())
        record = db.execute(
            select(SharedSnippet).where(SharedSnippet.token == token)
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise _db_unavailable("get_share", exc) from exc

    if record is None:
        try:
            raw = db.execute(
                text(
                    "SELECT token, user_id, code, result_json, created_at "
                    "FROM shares WHERE token = :t"
                ),
                {"t": token},
            ).first()
        except SQLAlchemyError as exc:
            raise _db_unavailable("get_share_fallback", exc) from exc

        if raw is None:
            _raise_share_not_found()

        token_val, user_id_val, code_val, result_json_val, created_at_val = raw
        created_at = _parse_created_at(created_at_val)

        if created_at is None:
            _raise_share_not_found()

        if _is_share_expired(created_at):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Shared result expired",
            )

        return _build_share_record(
            token=token_val,
            user_id=user_id_val,
            code=code_val,
            result_json=result_json_val,
            created_at=created_at,
        )

    created_at = _parse_created_at(record.created_at)

    if created_at is None:
        _raise_share_not_found()

    if _is_share_expired(created_at):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shared result expired",
        )

    return _build_share_record(
        token=record.token,
        user_id=record.user_id,
        code=record.code,
        result_json=record.result_json,
        created_at=created_at,
    )


@router.delete("/{token}", status_code=status.HTTP_204_NO_CONTENT)
def delete_share(
    token: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    try:
        record = db.execute(
            select(SharedSnippet).where(SharedSnippet.token == token)
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise _db_unavailable("delete_share_lookup", exc) from exc

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shared result not found",
        )

    # Enforce authorization: only admins or the snippet owner can delete
    if not current_user.is_admin and record.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Not authorized to delete this share",
        )

    # The share token is left out: `details` must be a JSON object for the
    # audit-log API, and audit entries never store tokens.
    try:
        record_audit(
            db,
            actor=current_user,
            action="delete_share",
            target_type="SharedSnippet",
            target_id=record.id,
            details={"owner_id": record.user_id},
        )

        db.delete(record)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable("delete_share", exc) from exc

    return
