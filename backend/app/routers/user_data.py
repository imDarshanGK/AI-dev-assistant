import json
import logging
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
    USER_DATA_PURGE_ATTEMPTS_TOTAL,
)
from ..schemas import (
    FavoriteCreateRequest,
    FavoriteRecord,
    HistoryCreateRequest,
    HistoryRecord,
    UserDataExportResponse,
    UserDataImportRequest,
    UserDataImportResponse,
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


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _require_non_empty_text(value: str | None, field: str, max_len: int) -> str:
    if not isinstance(value, str):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{field} must be a string",
        )
    trimmed = value.strip()
    if not trimmed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{field} must not be empty",
        )
    if len(trimmed) > max_len:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"{field} exceeds maximum length of {max_len} characters",
        )
    return trimmed


def _validate_result_json(result_json: str | None) -> str:
    if not isinstance(result_json, str):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="result_json must be a JSON string",
        )
    trimmed = result_json.strip()
    if not trimmed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="result_json must not be empty",
        )
    if len(trimmed.encode("utf-8")) > _MAX_RESULT_JSON_BYTES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"result_json exceeds maximum size of {_MAX_RESULT_JSON_BYTES} bytes",
        )
    try:
        json.loads(
            trimmed, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c))
        )
    except (json.JSONDecodeError, ValueError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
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


@router.get("/data-purge/preview", response_model=UserDataPurgePreviewResponse)
def preview_data_purge(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    preview = preview_user_data_purge(db, current_user)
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
    confirmation = _require_non_empty_text(
        payload.confirmation, "confirmation", _MAX_CONFIRMATION_LEN
    )
    try:
        result = purge_user_data(db, current_user, confirmation)
    except HTTPException:
        USER_DATA_PURGE_ATTEMPTS_TOTAL.labels(result="invalid_confirmation").inc()
        logger.warning(
            "user_data_purge_failed user_id=%s reason=invalid_confirmation",
            current_user.id,
        )
        raise

    if result.status == "deletion_already_scheduled":
        USER_DATA_PURGE_ATTEMPTS_TOTAL.labels(result="already_scheduled").inc()
        logger.info(
            "user_data_purge_already_scheduled user_id=%s scheduled_for=%s",
            current_user.id,
            result.deletion_scheduled_for,
        )
    else:
        USER_DATA_PURGE_ATTEMPTS_TOTAL.labels(result="scheduled").inc()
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
            "user_data_purge_scheduled user_id=%s scheduled_for=%s",
            current_user.id,
            result.deletion_scheduled_for,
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
    records = _list_owned_records(db, QueryHistory, current_user.id, limit, offset)

    return [
        HistoryRecord(
            id=record.id,
            action=record.action,
            code=record.code,
            result_json=record.result_json,
            created_at=record.created_at.isoformat(),
        )
        for record in records
    ]


@router.post("/history", response_model=HistoryRecord)
def create_history(
    payload: HistoryCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    action = _require_non_empty_text(payload.action, "action", _MAX_ACTION_LEN)
    code = _require_non_empty_text(payload.code, "code", _MAX_CODE_LEN)
    result_json = _validate_result_json(payload.result_json)

    record = QueryHistory(
        user_id=current_user.id,
        action=action,
        code=code,
        result_json=result_json,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable("create_history", current_user.id, exc) from exc

    USER_DATA_HISTORY_OPERATIONS_TOTAL.labels(
        operation="create", result="success"
    ).inc()
    logger.info(
        "user_history_created user_id=%s history_id=%s",
        current_user.id,
        record.id,
    )

    return HistoryRecord(
        id=record.id,
        action=record.action,
        code=record.code,
        result_json=record.result_json,
        created_at=record.created_at.isoformat(),
    )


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
    try:
        record = db.execute(
            select(QueryHistory).where(
                QueryHistory.id == history_id, QueryHistory.user_id == current_user.id
            )
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise _db_unavailable("delete_history", current_user.id, exc) from exc

    if record is None:
        USER_DATA_HISTORY_OPERATIONS_TOTAL.labels(
            operation="delete", result="not_found"
        ).inc()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="History record not found"
        )

    try:
        db.delete(record)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable("delete_history", current_user.id, exc) from exc

    USER_DATA_HISTORY_OPERATIONS_TOTAL.labels(
        operation="delete", result="success"
    ).inc()
    logger.info(
        "user_history_deleted user_id=%s history_id=%s",
        current_user.id,
        history_id,
    )

    return {"status": "deleted", "history_id": history_id}


@router.delete("/history")
def clear_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    deleted = _clear_owned_records(db, QueryHistory, current_user.id)

    USER_DATA_HISTORY_OPERATIONS_TOTAL.labels(operation="clear", result="success").inc()
    logger.info(
        "user_history_cleared user_id=%s deleted=%s",
        current_user.id,
        deleted,
    )

    return {"status": "cleared", "deleted": deleted}


@router.get("/favorites", response_model=list[FavoriteRecord])
def list_favorites(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    records = _list_owned_records(db, FavoriteResult, current_user.id, limit, offset)

    return [
        FavoriteRecord(
            id=record.id,
            title=record.title,
            action=record.action,
            code=record.code,
            result_json=record.result_json,
            created_at=record.created_at.isoformat(),
        )
        for record in records
    ]


@router.post("/favorites", response_model=FavoriteRecord)
def create_favorite(
    payload: FavoriteCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    title = _require_non_empty_text(payload.title, "title", _MAX_TITLE_LEN)
    action = _require_non_empty_text(payload.action, "action", _MAX_ACTION_LEN)
    code = _require_non_empty_text(payload.code, "code", _MAX_CODE_LEN)
    result_json = _validate_result_json(payload.result_json)

    record = FavoriteResult(
        user_id=current_user.id,
        title=title,
        action=action,
        code=code,
        result_json=result_json,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable("create_favorite", current_user.id, exc) from exc

    USER_DATA_FAVORITE_OPERATIONS_TOTAL.labels(
        operation="create", result="success"
    ).inc()
    logger.info(
        "user_favorite_created user_id=%s favorite_id=%s",
        current_user.id,
        record.id,
    )

    return FavoriteRecord(
        id=record.id,
        title=record.title,
        action=record.action,
        code=record.code,
        result_json=record.result_json,
        created_at=record.created_at.isoformat(),
    )


@router.delete("/favorites/{favorite_id}")
def delete_favorite(
    favorite_id: int = Path(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        record = db.execute(
            select(FavoriteResult).where(
                FavoriteResult.id == favorite_id,
                FavoriteResult.user_id == current_user.id,
            )
        ).scalar_one_or_none()
    except SQLAlchemyError as exc:
        raise _db_unavailable("delete_favorite", current_user.id, exc) from exc

    if record is None:
        USER_DATA_FAVORITE_OPERATIONS_TOTAL.labels(
            operation="delete", result="not_found"
        ).inc()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Favorite not found"
        )

    try:
        db.delete(record)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise _db_unavailable("delete_favorite", current_user.id, exc) from exc

    USER_DATA_FAVORITE_OPERATIONS_TOTAL.labels(
        operation="delete", result="success"
    ).inc()
    logger.info(
        "user_favorite_deleted user_id=%s favorite_id=%s",
        current_user.id,
        favorite_id,
    )

    return {"status": "deleted", "favorite_id": favorite_id}


@router.delete("/favorites")
def clear_favorites(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    deleted = _clear_owned_records(db, FavoriteResult, current_user.id)

    USER_DATA_FAVORITE_OPERATIONS_TOTAL.labels(
        operation="clear", result="success"
    ).inc()
    logger.info(
        "user_favorites_cleared user_id=%s deleted=%s",
        current_user.id,
        deleted,
    )
    return {"status": "cleared", "deleted": deleted}


@router.get("/export", response_model=UserDataExportResponse)
def export_user_data(
    current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    histories = (
        db.execute(
            select(QueryHistory)
            .where(QueryHistory.user_id == current_user.id)
            .order_by(QueryHistory.id.asc())
        )
        .scalars()
        .all()
    )
    favorites = (
        db.execute(
            select(FavoriteResult)
            .where(FavoriteResult.user_id == current_user.id)
            .order_by(FavoriteResult.id.asc())
        )
        .scalars()
        .all()
    )

    return UserDataExportResponse(
        history=[
            HistoryRecord(
                id=h.id,
                action=h.action,
                code=h.code,
                result_json=h.result_json,
                created_at=h.created_at.isoformat() if h.created_at else "",
            )
            for h in histories
        ],
        favorites=[
            FavoriteRecord(
                id=f.id,
                title=f.title,
                action=f.action,
                code=f.code,
                result_json=f.result_json,
                created_at=f.created_at.isoformat() if f.created_at else "",
            )
            for f in favorites
        ],
    )


@router.post("/import", response_model=UserDataImportResponse)
def import_user_data(
    payload: UserDataImportRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    imported_history = []
    imported_favorites = []

    for h in payload.history:
        record = QueryHistory(
            user_id=current_user.id,
            action=h.action,
            code=h.code,
            result_json=h.result_json,
        )
        db.add(record)
        imported_history.append(record)

    for f in payload.favorites:
        record = FavoriteResult(
            user_id=current_user.id,
            title=f.title,
            action=f.action,
            code=f.code,
            result_json=f.result_json,
        )
        db.add(record)
        imported_favorites.append(record)

    db.commit()

    return UserDataImportResponse(
        status="success",
        imported_history_count=len(imported_history),
        imported_favorites_count=len(imported_favorites),
    )
