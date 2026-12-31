"""Focused error-handling tests for the audit logging service (#1297)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from app.services.audit import _classify_audit_error, record_audit
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError


def _make_actor():
    return SimpleNamespace(id=1, email="admin@example.com")


@pytest.mark.parametrize(
    ("exc", "expected_reason"),
    [
        (TimeoutError("db timed out"), "timeout"),
        (
            IntegrityError("INSERT", {}, Exception("constraint secret")),
            "integrity_error",
        ),
        (
            OperationalError("SELECT", {}, Exception("host secret")),
            "persistence_unavailable",
        ),
        (SQLAlchemyError("generic db secret"), "persistence_error"),
        (TypeError("not serializable"), "serialization_error"),
        (ValueError("bad value"), "serialization_error"),
        (RuntimeError("unexpected secret"), "unexpected_error"),
    ],
)
def test_classify_audit_error(exc, expected_reason):
    assert _classify_audit_error(exc) == expected_reason


@pytest.mark.parametrize(
    ("exc", "expected_reason"),
    [
        (TimeoutError("secret-timeout-detail"), "timeout"),
        (
            OperationalError("INSERT", {}, Exception("secret-db-host")),
            "persistence_unavailable",
        ),
        (RuntimeError("secret-internal-trace"), "unexpected_error"),
    ],
)
def test_record_audit_logs_reason_without_leaking_detail(caplog, exc, expected_reason):
    db = MagicMock()
    db.flush.side_effect = exc

    with caplog.at_level("ERROR", logger="app.services.audit"):
        with pytest.raises(type(exc)):
            record_audit(
                db,
                actor=_make_actor(),
                action="role.update",
                target_type="user",
                target_id=42,
            )

    assert f"reason={expected_reason}" in caplog.text
    assert f"error_type={type(exc).__name__}" in caplog.text
    assert str(exc) not in caplog.text
