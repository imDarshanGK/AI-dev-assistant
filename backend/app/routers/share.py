import datetime as _dt
import json
import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SharedSnippet, User
from ..schemas import ShareCreateRequest, ShareRecord
from ..security import get_current_user
from ..services.audit import record_audit

logger = logging.getLogger("app.routers.share")

router = APIRouter(prefix="/share", tags=["Share"])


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


@router.post("/", response_model=ShareRecord)
def create_share(
    payload: ShareCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from ..database import Base as _Base

    try:
        serialized_result = json.dumps(payload.result)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail="Share result must be valid JSON",
        ) from exc

    try:
        _Base.metadata.create_all(bind=db.get_bind())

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
    # ensure tables exist (test environment may patch engine)
    # ensure tables exist on the current DB bind (use the session's bind)
    from ..database import Base as _Base

    try:
        _Base.metadata.create_all(bind=db.get_bind())
        record = db.execute(
            select(SharedSnippet).where(SharedSnippet.token == token)
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise _db_unavailable("get_share", exc) from exc

    if record is None:
        # fallback: try raw SQL in case ORM mapping/env differences hide the record
        try:
            raw = db.execute(
                text(
                    "SELECT token, user_id, code, result_json, created_at FROM shares WHERE token = :t"
                ),
                {"t": token},
            ).first()
        except SQLAlchemyError as exc:
            raise _db_unavailable("get_share_fallback", exc) from exc

        if raw is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Shared result not found or expired",
            )

        # parse created_at which may be string or datetime
        token_val, user_id_val, code_val, result_json_val, created_at_val = raw

        created_at = created_at_val
        if isinstance(created_at, str):
            try:
                created_at = _dt.datetime.fromisoformat(created_at)
            except Exception:
                try:
                    created_at = _dt.datetime.strptime(
                        created_at, "%Y-%m-%d %H:%M:%S.%f"
                    )
                except Exception:
                    created_at = None

        if created_at is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Shared result not found or expired",
            )

        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=_dt.timezone.utc)

        if created_at < _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=7):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Shared result expired"
            )

        return ShareRecord(
            id=token_val,
            user_id=user_id_val,
            action="share",
            code=code_val,
            result=_parse_result_json(result_json_val, token=token_val),
            created_at=created_at.isoformat(),
        )

    # expire shares older than 7 days — normalize tzinfo if necessary
    created_at = record.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)

    if created_at < datetime.now(timezone.utc) - timedelta(days=7):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Shared result expired"
        )

    return ShareRecord(
        id=record.token,
        user_id=record.user_id,
        action="share",
        code=record.code,
        result=_parse_result_json(record.result_json, token=record.token),
        created_at=created_at.isoformat(),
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
            status_code=status.HTTP_404_NOT_FOUND, detail="Shared result not found"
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
