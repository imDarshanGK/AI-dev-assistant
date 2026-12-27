import datetime as _dt
import json
import logging
import re
import secrets
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SharedSnippet, User
from ..observability import (
    SHARE_OPERATION_DURATION_SECONDS,
    SHARE_OPERATIONS_TOTAL,
    metrics_enabled,
)
from ..schemas import ShareCreateRequest, ShareRecord
from ..security import get_current_user
from ..services.audit import record_audit

logger = logging.getLogger("app.routers.share")

router = APIRouter(prefix="/share", tags=["Share"])

_MAX_ACTION_LEN = 64
_MAX_CODE_LEN = 200_000
_MAX_TOKEN_LEN = 64
_MAX_RESULT_JSON_BYTES = 512_000
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _require_non_empty_text(value: str | None, field: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field} must be a string",
        )
    trimmed = value.strip()
    if not trimmed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field} must not be empty",
        )
    if len(trimmed) > max_len:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{field} exceeds maximum length of {max_len} characters",
        )
    return trimmed


def _validate_token(token: str | None) -> str:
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
    if len(cleaned) > _MAX_TOKEN_LEN or not _TOKEN_RE.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid share token format",
        )
    return cleaned


def _validate_result_payload(result: object) -> str:
    if not isinstance(result, dict):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Share result must be a JSON object",
        )
    try:
        serialized = json.dumps(result, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Share result must be valid JSON",
        ) from exc
    if len(serialized.encode("utf-8")) > _MAX_RESULT_JSON_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Share result exceeds maximum size of {_MAX_RESULT_JSON_BYTES} bytes",
        )
    return serialized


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


_HTTP_STATUS_RESULTS = {
    403: "forbidden",
    404: "not_found",
    422: "validation_error",
    503: "db_error",
}


@contextmanager
def _observe_share_op(operation: str):
    start = time.perf_counter()
    state: dict[str, str | None] = {"result": None}

    def set_result(value: str) -> None:
        state["result"] = value

    try:
        yield set_result
        if state["result"] is None:
            state["result"] = "success"
    except HTTPException as exc:
        if state["result"] is None:
            state["result"] = _HTTP_STATUS_RESULTS.get(exc.status_code, "error")
        raise
    except Exception as exc:
        if state["result"] is None:
            state["result"] = "error"
        duration_ms = (time.perf_counter() - start) * 1000
        logger.error(
            "share_operation_failed operation=%s error_type=%s duration_ms=%.2f",
            operation,
            type(exc).__name__,
            duration_ms,
        )
        raise
    finally:
        elapsed = time.perf_counter() - start
        result = state["result"] or "error"
        if result in {"success", "fallback_hit"}:
            logger.info(
                "share_operation_completed operation=%s result=%s duration_ms=%.2f",
                operation,
                result,
                elapsed * 1000,
            )
        elif result != "db_error":
            logger.warning(
                "share_operation_rejected operation=%s result=%s duration_ms=%.2f",
                operation,
                result,
                elapsed * 1000,
            )
        if metrics_enabled():
            SHARE_OPERATIONS_TOTAL.labels(operation=operation, result=result).inc()
            SHARE_OPERATION_DURATION_SECONDS.labels(operation=operation).observe(
                elapsed
            )


@router.post("/", response_model=ShareRecord)
def create_share(
    payload: ShareCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    from ..database import Base as _Base

    with _observe_share_op("create_share") as set_result:
        action = _require_non_empty_text(payload.action, "action", _MAX_ACTION_LEN)
        code = _require_non_empty_text(payload.code, "code", _MAX_CODE_LEN)
        serialized_result = _validate_result_payload(payload.result)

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
            set_result("token_collision")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Could not create share token",
            )

        record = SharedSnippet(
            token=token,
            user_id=current_user.id,
            code=code,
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
            action=action,
            code=record.code,
            result=_parse_result_json(record.result_json, token=record.token),
            created_at=record.created_at.isoformat(),
        )


@router.get("/{token}", response_model=ShareRecord)
def get_share(token: str, db: Session = Depends(get_db)):
    with _observe_share_op("get_share") as set_result:
        clean_token = _validate_token(token)

        from ..database import Base as _Base

        try:
            _Base.metadata.create_all(bind=db.get_bind())
            record = db.execute(
                select(SharedSnippet).where(SharedSnippet.token == clean_token)
            ).scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise _db_unavailable("get_share", exc) from exc

        if record is None:
            try:
                raw = db.execute(
                    text(
                        "SELECT token, user_id, code, result_json, created_at FROM shares WHERE token = :t"
                    ),
                    {"t": clean_token},
                ).first()
            except SQLAlchemyError as exc:
                raise _db_unavailable("get_share_fallback", exc) from exc

            if raw is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Shared result not found or expired",
                )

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
                set_result("expired")
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Shared result expired",
                )

            parsed = _parse_result_json(result_json_val, token=token_val)
            set_result("fallback_hit")
            return ShareRecord(
                id=token_val,
                user_id=user_id_val,
                action="share",
                code=code_val,
                result=parsed,
                created_at=created_at.isoformat(),
            )

        created_at = record.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)

        if created_at < datetime.now(timezone.utc) - timedelta(days=7):
            set_result("expired")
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
    with _observe_share_op("delete_share"):
        clean_token = _validate_token(token)

        try:
            record = db.execute(
                select(SharedSnippet).where(SharedSnippet.token == clean_token)
            ).scalar_one_or_none()
        except SQLAlchemyError as exc:
            raise _db_unavailable("delete_share_lookup", exc) from exc

        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Shared result not found"
            )

        if not current_user.is_admin and record.user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to delete this share",
            )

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
