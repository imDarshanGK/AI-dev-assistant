"""Audit logging for privileged admin actions.

Writes append-only :class:`~app.models.AuditLog` rows. Sensitive values in the
free-form ``details`` payload are redacted before they are persisted so the
trail never stores secrets, tokens, or password material.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from ..models import AuditLog, User
from ..observability import (
    AUDIT_OPERATION_DURATION_SECONDS,
    AUDIT_OPERATIONS_TOTAL,
    metrics_enabled,
)

logger = logging.getLogger(__name__)

# Substrings that mark a field as sensitive; matched case-insensitively against
# the key name. Matching values are replaced with ``REDACTED`` before storage.
_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "credential",
)

REDACTED = "***REDACTED***"

MAX_ACTION_LENGTH = 100
MAX_TARGET_TYPE_LENGTH = 64
MAX_TARGET_ID_LENGTH = 128
MAX_DETAILS_JSON_BYTES = 16_384


def _is_sensitive(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_PARTS)


def _classify_audit_error(exc: Exception) -> str:
    """Map an audit persistence exception to a stable, non-leaking reason label."""
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, IntegrityError):
        return "integrity_error"
    if isinstance(exc, OperationalError):
        return "persistence_unavailable"
    if isinstance(exc, SQLAlchemyError):
        return "persistence_error"
    if isinstance(exc, (TypeError, ValueError)):
        return "serialization_error"
    return "unexpected_error"


def redact(value: Any) -> Any:
    """Recursively replace sensitive values in dicts/lists with a placeholder."""
    if isinstance(value, dict):
        return {
            k: (REDACTED if _is_sensitive(str(k)) else redact(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    return value


def _validate_non_empty_str(value: Any, field: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field} must not be empty")
    if len(cleaned) > max_length:
        raise ValueError(f"{field} must be at most {max_length} characters")
    return cleaned


def _validate_optional_str(value: Any, field: str, max_length: int) -> str | None:
    if value is None:
        return None
    return _validate_non_empty_str(value, field, max_length)


def _validate_target_id(target_id: str | int | None) -> str | None:
    if target_id is None:
        return None
    if isinstance(target_id, bool) or not isinstance(target_id, (str, int)):
        raise ValueError("target_id must be a string or integer")
    cleaned = str(target_id).strip()
    if not cleaned:
        raise ValueError("target_id must not be empty")
    if len(cleaned) > MAX_TARGET_ID_LENGTH:
        raise ValueError(f"target_id must be at most {MAX_TARGET_ID_LENGTH} characters")
    return cleaned


def _validate_ip_address(ip_address: str | None) -> str | None:
    if ip_address is None:
        return None
    if not isinstance(ip_address, str):
        raise ValueError("ip_address must be a string")
    cleaned = ip_address.strip()
    if not cleaned:
        raise ValueError("ip_address must not be empty")
    if cleaned == "testclient":
        return cleaned
    try:
        parsed = ipaddress.ip_address(cleaned)
    except ValueError as exc:
        raise ValueError("ip_address must be a valid IPv4 or IPv6 address") from exc
    return str(parsed)


def _serialize_details(details: dict[str, Any] | None) -> str | None:
    if details is None:
        return None
    if not isinstance(details, dict):
        raise ValueError("details must be a dictionary")
    safe_details = redact(details)
    try:
        serialized = json.dumps(safe_details, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("details must be JSON-serializable") from exc
    if len(serialized.encode("utf-8")) > MAX_DETAILS_JSON_BYTES:
        raise ValueError(
            f"details must not exceed {MAX_DETAILS_JSON_BYTES} bytes when serialized"
        )
    return serialized


@contextmanager
def _observe_audit(operation: str) -> Iterator[None]:
    """Record Prometheus count and duration metrics when metrics are enabled."""
    if not metrics_enabled():
        yield
        return

    start_time = time.perf_counter()
    status = "success"
    try:
        yield
    except Exception:
        status = "error"
        raise
    finally:
        duration = time.perf_counter() - start_time
        AUDIT_OPERATION_DURATION_SECONDS.labels(operation=operation).observe(duration)
        AUDIT_OPERATIONS_TOTAL.labels(operation=operation, status=status).inc()


def record_audit(
    db: Session,
    *,
    actor: User,
    action: str,
    target_type: str | None = None,
    target_id: str | int | None = None,
    details: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """Persist a single audit entry for ``actor`` and return it.

    ``details`` is redacted and serialised to JSON. The caller is responsible
    for committing the surrounding transaction.
    """
    actor_id = getattr(actor, "id", None)
    with _observe_audit("record_audit"):
        try:
            if db is None:
                raise ValueError("db session is required")
            if actor is None:
                raise ValueError("actor is required")
            if actor_id is None or isinstance(actor_id, bool):
                raise ValueError("actor.id is required")
            actor_email = _validate_non_empty_str(
                getattr(actor, "email", None), "actor.email", 320
            )
            clean_action = _validate_non_empty_str(action, "action", MAX_ACTION_LENGTH)
            clean_target_type = _validate_optional_str(
                target_type, "target_type", MAX_TARGET_TYPE_LENGTH
            )
            clean_target_id = _validate_target_id(target_id)
            serialized_details = _serialize_details(details)
            clean_ip = _validate_ip_address(ip_address)

            entry = AuditLog(
                actor_id=actor_id,
                actor_email=actor_email,
                action=clean_action,
                target_type=clean_target_type,
                target_id=clean_target_id,
                details=serialized_details,
                ip_address=clean_ip,
            )
            db.add(entry)
            db.flush()
        except Exception as exc:
            reason = _classify_audit_error(exc)
            logger.error(
                "audit_record_failed reason=%s action=%s actor_id=%s target_type=%s error_type=%s",
                reason,
                action,
                actor_id,
                target_type,
                type(exc).__name__,
            )
            raise

    logger.info(
        "audit_recorded action=%s actor_id=%s target_type=%s target_id=%s",
        clean_action,
        actor_id,
        clean_target_type,
        entry.target_id,
    )
    return entry
