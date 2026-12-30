"""Admin router — privileged actions and the audit-log query API.

Every state-changing endpoint here is gated behind :func:`require_admin` and
records an append-only entry via :func:`record_audit`, giving a tamper-evident
trail of who did what and when.
"""

import json
import logging
import time
from collections.abc import Callable
from contextlib import contextmanager

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AuditLog, User
from ..observability import (
    ADMIN_OPERATION_DURATION_SECONDS,
    ADMIN_OPERATIONS_TOTAL,
    metrics_enabled,
)
from ..schemas import AuditLogRecord, MessageResponse, RoleUpdateRequest
from ..security import require_admin
from ..services.audit import record_audit
from ..services.user_deletion import delete_user_shares

logger = logging.getLogger("app.routers.admin")

router = APIRouter(prefix="/admin", tags=["Admin"])


def _client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


_ADMIN_HTTP_RESULTS = {
    400: "rejected",
    404: "not_found",
    503: "db_error",
}


@contextmanager
def _observe_admin_op(operation: str, actor_id: int):
    start = time.perf_counter()
    result = "success"
    try:
        yield
    except HTTPException as exc:
        result = _ADMIN_HTTP_RESULTS.get(exc.status_code, "error")
        raise
    except Exception as exc:
        result = "error"
        duration_ms = (time.perf_counter() - start) * 1000
        logger.error(
            "admin_operation_failed operation=%s actor_id=%s error_type=%s duration_ms=%.2f",
            operation,
            actor_id,
            type(exc).__name__,
            duration_ms,
        )
        raise
    finally:
        elapsed = time.perf_counter() - start
        duration_ms = elapsed * 1000
        if result == "success":
            logger.info(
                "admin_operation_completed operation=%s actor_id=%s duration_ms=%.2f",
                operation,
                actor_id,
                duration_ms,
            )
        elif result in {"rejected", "not_found"}:
            logger.warning(
                "admin_operation_rejected operation=%s actor_id=%s result=%s duration_ms=%.2f",
                operation,
                actor_id,
                result,
                duration_ms,
            )
        if metrics_enabled():
            ADMIN_OPERATIONS_TOTAL.labels(operation=operation, result=result).inc()
            ADMIN_OPERATION_DURATION_SECONDS.labels(operation=operation).observe(
                elapsed
            )


def _db_unavailable(operation: str, actor_id: int, exc: Exception) -> HTTPException:
    logger.error(
        "admin_db_operation_failed operation=%s actor_id=%s detail=%s",
        operation,
        actor_id,
        exc,
        exc_info=True,
    )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="A database error occurred while processing your request",
    )


def _get_user_or_404(db: Session, user_id: int, actor_id: int) -> User:
    try:
        user = db.get(User, user_id)
    except SQLAlchemyError as exc:
        raise _db_unavailable("get_user", actor_id, exc) from exc
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="User not found"
        )
    return user


def _parse_details(raw: str | None) -> dict | None:
    """Decode an entry's stored ``details``.

    Entries written through ``record_audit`` hold a JSON object. Rows written
    before share deletions used it hold a plain sentence, and one such row must
    not make the whole listing fail, so anything else is returned as a message.
    """
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {"message": raw}
    return parsed if isinstance(parsed, dict) else {"message": raw}


def _to_record(entry: AuditLog) -> AuditLogRecord:
    return AuditLogRecord(
        id=entry.id,
        actor_id=entry.actor_id,
        actor_email=entry.actor_email,
        action=entry.action,
        target_type=entry.target_type,
        target_id=entry.target_id,
        details=_parse_details(entry.details),
        ip_address=entry.ip_address,
        created_at=entry.created_at.isoformat(),
    )


@router.get("/audit-logs", response_model=list[AuditLogRecord])
def list_audit_logs(
    action: str | None = Query(
        None, min_length=1, max_length=100, description="Filter by exact action name."
    ),
    actor_id: int | None = Query(
        None, ge=1, description="Filter by acting admin's id."
    ),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Return audit entries, newest first. Admin only."""
    with _observe_admin_op("list_audit_logs", admin.id):
        query = select(AuditLog).order_by(AuditLog.id.desc())
        if action is not None:
            query = query.where(AuditLog.action == action)
        if actor_id is not None:
            query = query.where(AuditLog.actor_id == actor_id)

        try:
            entries = db.execute(query.limit(limit).offset(offset)).scalars().all()
        except SQLAlchemyError as exc:
            raise _db_unavailable("list_audit_logs", admin.id, exc) from exc
        return [_to_record(entry) for entry in entries]


def _commit_audited_change(
    db: Session,
    *,
    operation: str,
    admin: User,
    request: Request,
    action: str,
    target_id: int,
    details: dict,
    mutate: Callable[[], None] | None = None,
) -> None:
    """Apply an optional DB mutation, record an audit row, and commit safely."""
    try:
        if mutate is not None:
            mutate()
        record_audit(
            db,
            actor=admin,
            action=action,
            target_type="user",
            target_id=target_id,
            details=details,
            ip_address=_client_ip(request),
        )
        db.commit()
    except SQLAlchemyError as exc:
        try:
            db.rollback()
        except SQLAlchemyError as rollback_exc:
            logger.error(
                "admin_db_rollback_failed operation=%s actor_id=%s error_type=%s",
                operation,
                admin.id,
                type(rollback_exc).__name__,
                exc_info=True,
            )

        raise _db_unavailable(operation, admin.id, exc) from exc


@router.put("/users/{user_id}/role", response_model=MessageResponse)
def update_user_role(
    payload: RoleUpdateRequest,
    request: Request,
    user_id: int = Path(..., ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Grant or revoke a user's admin role, recording the change in the audit log."""
    with _observe_admin_op("update_user_role", admin.id):
        user = _get_user_or_404(db, user_id, admin.id)

        previous = user.is_admin

        def _apply_role() -> None:
            user.is_admin = payload.is_admin

        _commit_audited_change(
            db,
            operation="update_user_role",
            admin=admin,
            request=request,
            action="user.role_update",
            target_id=user.id,
            details={"from": previous, "to": payload.is_admin, "email": user.email},
            mutate=_apply_role,
        )
        return MessageResponse(
            message=f"User {user_id} admin role set to {payload.is_admin}."
        )


@router.delete("/users/{user_id}", response_model=MessageResponse)
def delete_user(
    request: Request,
    user_id: int = Path(..., ge=1),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """Delete a user account, recording the action in the audit log."""
    with _observe_admin_op("delete_user", admin.id):
        if user_id == admin.id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Admins cannot delete their own account",
            )

        user = _get_user_or_404(db, user_id, admin.id)
        email = user.email

        def _remove_user() -> None:
            delete_user_shares(db, user_id)
            db.delete(user)

        _commit_audited_change(
            db,
            operation="delete_user",
            admin=admin,
            request=request,
            action="user.delete",
            target_id=user_id,
            details={"email": email},
            mutate=_remove_user,
        )
        return MessageResponse(message=f"User {user_id} deleted.")
