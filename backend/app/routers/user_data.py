import json
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass
from http import HTTPStatus
from typing import cast

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from sqlalchemy import CursorResult, delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import FavoriteResult, QueryHistory, User
from ..observability import (
    USER_DATA_FAVORITE_OPERATIONS_TOTAL,
    USER_DATA_HISTORY_OPERATIONS_TOTAL,
    USER_DATA_OPERATION_DURATION_SECONDS,
    USER_DATA_PURGE_ATTEMPTS_TOTAL,
    metrics_enabled,
)
from ..schemas import (
    FavoriteCreateRequest,
    FavoriteRecord,
    HistoryCreateRequest,
    HistoryRecord,
    UserDataPurgePreviewResponse,
    UserDataPurgeRequest,
    UserDataPurgeResponse,
)
from ..security import get_current_user
from ..services.audit import record_audit
from ..services.user_deletion import preview_user_data_purge, purge_user_data

logger = logging.getLogger("app.routers.user_data")

router = APIRouter(prefix="/user", tags=["User Data"])

_MAX_ACTION_LEN = 64
_MAX_TITLE_LEN = 200
_MAX_CODE_LEN = 200_000
_MAX_RESULT_JSON_BYTES = 512_000
_MAX_CONFIRMATION_LEN = 128

_USER_DATA_HTTP_RESULTS = {
    status.HTTP_404_NOT_FOUND: "not_found",
    status.HTTP_503_SERVICE_UNAVAILABLE: "db_error",
}


@dataclass
class _OperationContext:
    """Mutable state for tracking outcome and elapsed time of a user-data operation."""

    start: float
    result: str = "success"

    def set_result(self, value: str) -> None:
        self.result = value

    def elapsed_ms(self) -> float:
        return (time.perf_counter() - self.start) * 1000


@contextmanager
def _observe_user_data_op(
    *,
    resource: str,
    operation: str,
    user_id: int,
    counter=None,
    use_operation_label: bool = True,
    bad_request_result: str = "validation_error",
):
    """Record duration, outcome counter, and structured failure/rejection logs."""
    ctx = _OperationContext(start=time.perf_counter())
    try:
        yield ctx
    except HTTPException as exc:
        if exc.status_code in (
            status.HTTP_400_BAD_REQUEST,
            HTTPStatus.UNPROCESSABLE_ENTITY,
        ):
            ctx.result = bad_request_result
        else:
            ctx.result = _USER_DATA_HTTP_RESULTS.get(exc.status_code, "error")
        raise
    except Exception as exc:
        ctx.result = "error"
        logger.error(
            "user_data_operation_failed resource=%s operation=%s user_id=%s error_type=%s duration_ms=%.2f",
            resource,
            operation,
            user_id,
            type(exc).__name__,
            ctx.elapsed_ms(),
        )
        raise
    finally:
        elapsed = time.perf_counter() - ctx.start
        if ctx.result in {"not_found", "validation_error", "invalid_confirmation"}:
            logger.warning(
                "user_data_operation_rejected resource=%s operation=%s user_id=%s result=%s duration_ms=%.2f",
                resource,
                operation,
                user_id,
                ctx.result,
                elapsed * 1000,
            )
        if metrics_enabled():
            USER_DATA_OPERATION_DURATION_SECONDS.labels(
                resource=resource, operation=operation
            ).observe(elapsed)
            if counter is not None:
                if use_operation_label:
                    counter.labels(operation=operation, result=ctx.result).inc()
                else:
                    counter.labels(result=ctx.result).inc()


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _require_non_empty_text(value: str | None, field: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=f"{field} must be a string",
        )
    trimmed = value.strip()
    if not trimmed:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=f"{field} must not be empty",
        )
    if len(trimmed) > max_len:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=f"{field} exceeds maximum length of {max_len} characters",
        )
    return trimmed


def _validate_result_json(result_json: str | None) -> str:
    if not isinstance(result_json, str):
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="result_json must be a JSON string",
        )
    trimmed = result_json.strip()
    if not trimmed:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="result_json must not be empty",
        )
    if len(trimmed.encode("utf-8")) > _MAX_RESULT_JSON_BYTES:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=f"result_json exceeds maximum size of {_MAX_RESULT_JSON_BYTES} bytes",
        )
    try:
        json.loads(
            trimmed, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c))
        )
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail="result_json must be valid JSON",
        ) from exc
    return trimmed


def _db_unavailable(operation: str, user_id: int, exc: Exception) -> HTTPException:
    logger.error(
        "user_data_db_operation_failed operation=%s user_id=%s detail=%s",
        operation,
        user_id,
        exc,
        exc_info=True,
    )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="A database error occurred while processing your request",
    )


def _list_owned_records(db: Session, model, user_id: int, limit: int, offset: int):
    try:
        return (
            db.execute(
                select(model)
                .where(model.user_id == user_id)
                .order_by(model.id.desc())
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
    except SQLAlchemyError as exc:
        raise _db_unavailable(f"list_{model.__name__}", user_id, exc) from exc


def _clear_owned_records(db: Session, model, user_id: int) -> int:
    try:
        result = db.execute(delete(model).where(model.user_id == user_id))
        db.commit()
        return cast(CursorResult, result).rowcount or 0
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable(f"clear_{model.__name__}", user_id, exc) from exc


def _create_owned_record(
    db: Session,
    model,
    *,
    user_id: int,
    operation: str,
    log_event: str,
    id_field: str,
    ctx: _OperationContext,
    **fields,
):
    record = model(user_id=user_id, **fields)
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable(operation, user_id, exc) from exc

    logger.info(
        "%s user_id=%s %s=%s duration_ms=%.2f",
        log_event,
        user_id,
        id_field,
        record.id,
        ctx.elapsed_ms(),
    )
    return record


def _delete_owned_record(
    db: Session,
    model,
    *,
    record_id: int,
    user_id: int,
    operation: str,
    not_found_detail: str,
    log_event: str,
    id_field: str,
    ctx: _OperationContext,
) -> None:
    try:
        record = db.execute(
            select(model).where(model.id == record_id, model.user_id == user_id)
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise _db_unavailable(operation, user_id, exc) from exc

    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=not_found_detail
        )

    try:
        db.delete(record)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable(operation, user_id, exc) from exc

    logger.info(
        "%s user_id=%s %s=%s duration_ms=%.2f",
        log_event,
        user_id,
        id_field,
        record_id,
        ctx.elapsed_ms(),
    )


def _to_history_record(record: QueryHistory) -> HistoryRecord:
    return HistoryRecord(
        id=record.id,
        action=record.action,
        code=record.code,
        result_json=record.result_json,
        created_at=record.created_at.isoformat(),
    )


def _to_favorite_record(record: FavoriteResult) -> FavoriteRecord:
    return FavoriteRecord(
        id=record.id,
        title=record.title,
        action=record.action,
        code=record.code,
        result_json=record.result_json,
        created_at=record.created_at.isoformat(),
    )


@router.get("/data-purge/preview", response_model=UserDataPurgePreviewResponse)
def preview_data_purge(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with _observe_user_data_op(
        resource="purge",
        operation="preview",
        user_id=current_user.id,
    ) as ctx:
        preview = preview_user_data_purge(db, current_user)
        logger.info(
            "user_data_purge_previewed user_id=%s history_records=%s favorite_records=%s duration_ms=%.2f",
            current_user.id,
            preview.history_records,
            preview.favorite_records,
            ctx.elapsed_ms(),
        )
        return UserDataPurgePreviewResponse(
            user_id=preview.user_id,
            history_records=preview.history_records,
            favorite_records=preview.favorite_records,
            account_will_be_deleted=preview.account_will_be_deleted,
            confirmation_phrase=preview.confirmation_phrase,
            deletion_status=preview.deletion_status,
            retention_days=preview.retention_days,
            deletion_scheduled_for=preview.deletion_scheduled_for,
        )


@router.post("/data-purge", response_model=UserDataPurgeResponse)
def purge_data(
    payload: UserDataPurgeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with _observe_user_data_op(
        resource="purge",
        operation="purge",
        user_id=current_user.id,
        counter=USER_DATA_PURGE_ATTEMPTS_TOTAL,
        use_operation_label=False,
        bad_request_result="invalid_confirmation",
    ) as ctx:
        confirmation = _require_non_empty_text(
            payload.confirmation, "confirmation", _MAX_CONFIRMATION_LEN
        )
        result = purge_user_data(db, current_user, confirmation)

        if result.status == "deletion_already_scheduled":
            ctx.set_result("already_scheduled")
            logger.info(
                "user_data_purge_already_scheduled user_id=%s scheduled_for=%s duration_ms=%.2f",
                current_user.id,
                result.deletion_scheduled_for,
                ctx.elapsed_ms(),
            )
        else:
            ctx.set_result("scheduled")
            try:
                record_audit(
                    db,
                    actor=current_user,
                    action="user.self_delete",
                    target_type="user",
                    target_id=current_user.id,
                    details={
                        "scheduled_for": (
                            result.deletion_scheduled_for.isoformat()
                            if result.deletion_scheduled_for
                            else None
                        )
                    },
                    ip_address=_client_ip(request),
                )
                db.commit()
            except SQLAlchemyError as exc:
                db.rollback()
                raise _db_unavailable("purge_audit", current_user.id, exc) from exc
            logger.info(
                "user_data_purge_scheduled user_id=%s scheduled_for=%s duration_ms=%.2f",
                current_user.id,
                result.deletion_scheduled_for,
                ctx.elapsed_ms(),
            )

        return UserDataPurgeResponse(
            status=result.status,
            history_deleted=result.history_deleted,
            favorites_deleted=result.favorites_deleted,
            account_deleted=result.account_deleted,
            audit_recorded=result.audit_recorded,
            deletion_scheduled_for=result.deletion_scheduled_for,
            retention_days=result.retention_days,
        )


@router.get("/history", response_model=list[HistoryRecord])
def list_history(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with _observe_user_data_op(
        resource="history",
        operation="list",
        user_id=current_user.id,
        counter=USER_DATA_HISTORY_OPERATIONS_TOTAL,
    ) as ctx:
        records = _list_owned_records(db, QueryHistory, current_user.id, limit, offset)
        logger.info(
            "user_history_listed user_id=%s count=%s limit=%s offset=%s duration_ms=%.2f",
            current_user.id,
            len(records),
            limit,
            offset,
            ctx.elapsed_ms(),
        )
        return [_to_history_record(record) for record in records]


@router.post("/history", response_model=HistoryRecord)
def create_history(
    payload: HistoryCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with _observe_user_data_op(
        resource="history",
        operation="create",
        user_id=current_user.id,
        counter=USER_DATA_HISTORY_OPERATIONS_TOTAL,
    ) as ctx:
        action = _require_non_empty_text(payload.action, "action", _MAX_ACTION_LEN)
        code = _require_non_empty_text(payload.code, "code", _MAX_CODE_LEN)
        result_json = _validate_result_json(payload.result_json)

        record = _create_owned_record(
            db,
            QueryHistory,
            user_id=current_user.id,
            operation="create_history",
            log_event="user_history_created",
            id_field="history_id",
            ctx=ctx,
            action=action,
            code=code,
            result_json=result_json,
        )
        return _to_history_record(record)


@router.delete(
    "/history/{history_id}",
    responses={
        404: {
            "description": "History record not found or does not belong to the user."
        },
        503: {"description": "Database unavailable while trying to delete."},
    },
)
def delete_history(
    history_id: int = Path(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Delete a specific history record.

    **Edge Cases Handled:**
    - If the history_id does not exist, returns a 404 Not Found.
    - If the database is unreachable, returns a 503 Service Unavailable.
    """
    with _observe_user_data_op(
        resource="history",
        operation="delete",
        user_id=current_user.id,
        counter=USER_DATA_HISTORY_OPERATIONS_TOTAL,
    ) as ctx:
        _delete_owned_record(
            db,
            QueryHistory,
            record_id=history_id,
            user_id=current_user.id,
            operation="delete_history",
            not_found_detail="History record not found",
            log_event="user_history_deleted",
            id_field="history_id",
            ctx=ctx,
        )
        return {"status": "deleted", "history_id": history_id}


@router.delete("/history")
def clear_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with _observe_user_data_op(
        resource="history",
        operation="clear",
        user_id=current_user.id,
        counter=USER_DATA_HISTORY_OPERATIONS_TOTAL,
    ) as ctx:
        deleted = _clear_owned_records(db, QueryHistory, current_user.id)

        logger.info(
            "user_history_cleared user_id=%s deleted=%s duration_ms=%.2f",
            current_user.id,
            deleted,
            ctx.elapsed_ms(),
        )

        return {"status": "cleared", "deleted": deleted}


@router.get("/favorites", response_model=list[FavoriteRecord])
def list_favorites(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with _observe_user_data_op(
        resource="favorites",
        operation="list",
        user_id=current_user.id,
        counter=USER_DATA_FAVORITE_OPERATIONS_TOTAL,
    ) as ctx:
        records = _list_owned_records(
            db, FavoriteResult, current_user.id, limit, offset
        )
        logger.info(
            "user_favorites_listed user_id=%s count=%s limit=%s offset=%s duration_ms=%.2f",
            current_user.id,
            len(records),
            limit,
            offset,
            ctx.elapsed_ms(),
        )
        return [_to_favorite_record(record) for record in records]


@router.post("/favorites", response_model=FavoriteRecord)
def create_favorite(
    payload: FavoriteCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with _observe_user_data_op(
        resource="favorites",
        operation="create",
        user_id=current_user.id,
        counter=USER_DATA_FAVORITE_OPERATIONS_TOTAL,
    ) as ctx:
        title = _require_non_empty_text(payload.title, "title", _MAX_TITLE_LEN)
        action = _require_non_empty_text(payload.action, "action", _MAX_ACTION_LEN)
        code = _require_non_empty_text(payload.code, "code", _MAX_CODE_LEN)
        result_json = _validate_result_json(payload.result_json)

        record = _create_owned_record(
            db,
            FavoriteResult,
            user_id=current_user.id,
            operation="create_favorite",
            log_event="user_favorite_created",
            id_field="favorite_id",
            ctx=ctx,
            title=title,
            action=action,
            code=code,
            result_json=result_json,
        )
        return _to_favorite_record(record)


@router.delete("/favorites/{favorite_id}")
def delete_favorite(
    favorite_id: int = Path(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with _observe_user_data_op(
        resource="favorites",
        operation="delete",
        user_id=current_user.id,
        counter=USER_DATA_FAVORITE_OPERATIONS_TOTAL,
    ) as ctx:
        _delete_owned_record(
            db,
            FavoriteResult,
            record_id=favorite_id,
            user_id=current_user.id,
            operation="delete_favorite",
            not_found_detail="Favorite not found",
            log_event="user_favorite_deleted",
            id_field="favorite_id",
            ctx=ctx,
        )
        return {"status": "deleted", "favorite_id": favorite_id}


@router.delete("/favorites")
def clear_favorites(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    with _observe_user_data_op(
        resource="favorites",
        operation="clear",
        user_id=current_user.id,
        counter=USER_DATA_FAVORITE_OPERATIONS_TOTAL,
    ) as ctx:
        deleted = _clear_owned_records(db, FavoriteResult, current_user.id)

        logger.info(
            "user_favorites_cleared user_id=%s deleted=%s duration_ms=%.2f",
            current_user.id,
            deleted,
            ctx.elapsed_ms(),
        )

        return {"status": "cleared", "deleted": deleted}
