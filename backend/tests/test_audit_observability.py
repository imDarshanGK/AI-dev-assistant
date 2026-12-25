"""Tests for audit service observability metrics and logging."""

from __future__ import annotations

import logging

import pytest
from app import observability
from app.database import Base
from app.main import app
from app.models import AuditLog, User
from app.services.audit import REDACTED, record_audit
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TEST_SESSION_LOCAL = sessionmaker(bind=TEST_ENGINE)

client = TestClient(app)


@pytest.fixture(autouse=True)
def _tables():
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


def _create_actor(db, email: str = "audit-actor@example.com") -> User:
    actor = User(email=email, password_hash="hashed", is_admin=True)
    db.add(actor)
    db.commit()
    db.refresh(actor)
    return actor


def _counter_value(counter, **labels) -> float:
    return counter.labels(**labels)._value.get()


def _audit_duration_count(operation: str = "record_audit") -> float:
    for metric in observability.AUDIT_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name == "qyverixai_audit_operation_duration_seconds_count"
                and sample.labels.get("operation") == operation
            ):
                return sample.value
    return 0.0


def test_record_audit_exposes_metrics_and_safe_logs(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    db = TEST_SESSION_LOCAL()
    actor = _create_actor(db)

    before_total = _counter_value(
        observability.AUDIT_OPERATIONS_TOTAL,
        operation="record_audit",
        status="success",
    )
    before_duration_count = _audit_duration_count()

    with caplog.at_level(logging.INFO, logger="app.services.audit"):
        entry = record_audit(
            db,
            actor=actor,
            action="user.role_update",
            target_type="user",
            target_id=42,
            details={"api_key": "super-secret-value", "to": True},
        )
        db.commit()

    after_total = _counter_value(
        observability.AUDIT_OPERATIONS_TOTAL,
        operation="record_audit",
        status="success",
    )
    after_duration_count = _audit_duration_count()

    assert after_total == before_total + 1
    assert after_duration_count == before_duration_count + 1
    assert REDACTED in entry.details
    assert "super-secret-value" not in entry.details

    assert any("audit_recorded" in rec.message for rec in caplog.records)
    assert any("user.role_update" in rec.message for rec in caplog.records)
    assert all("super-secret-value" not in rec.message for rec in caplog.records)

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "qyverixai_audit_operations_total" in metrics_resp.text
    assert "qyverixai_audit_operation_duration_seconds" in metrics_resp.text
    assert 'operation="record_audit"' in metrics_resp.text
    db.close()


def test_record_audit_failure_records_error_metric_and_logs(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    db = TEST_SESSION_LOCAL()
    actor = _create_actor(db, email="audit-fail@example.com")

    def _boom():
        raise SQLAlchemyError("simulated flush error")

    monkeypatch.setattr(db, "flush", _boom)

    before_error = _counter_value(
        observability.AUDIT_OPERATIONS_TOTAL,
        operation="record_audit",
        status="error",
    )
    before_duration_count = _audit_duration_count()

    with caplog.at_level(logging.ERROR, logger="app.services.audit"):
        with pytest.raises(SQLAlchemyError, match="simulated flush error"):
            record_audit(
                db,
                actor=actor,
                action="user.delete",
                target_type="user",
                target_id=7,
            )

    after_error = _counter_value(
        observability.AUDIT_OPERATIONS_TOTAL,
        operation="record_audit",
        status="error",
    )
    after_duration_count = _audit_duration_count()

    assert after_error == before_error + 1
    assert after_duration_count == before_duration_count + 1
    assert any(
        "audit_record_failed" in rec.message and "SQLAlchemyError" in rec.message
        for rec in caplog.records
    )
    db.rollback()
    db.close()


def test_record_audit_respects_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    db = TEST_SESSION_LOCAL()
    actor = _create_actor(db, email="audit-disabled@example.com")

    before_success = _counter_value(
        observability.AUDIT_OPERATIONS_TOTAL,
        operation="record_audit",
        status="success",
    )
    before_duration_count = _audit_duration_count()

    record_audit(
        db,
        actor=actor,
        action="delete_share",
        target_type="SharedSnippet",
        target_id=9,
    )
    db.commit()

    after_success = _counter_value(
        observability.AUDIT_OPERATIONS_TOTAL,
        operation="record_audit",
        status="success",
    )
    after_duration_count = _audit_duration_count()

    assert after_success == before_success
    assert after_duration_count == before_duration_count

    stored = db.execute(select(AuditLog)).scalars().all()
    assert len(stored) == 1
    assert stored[0].action == "delete_share"
    db.close()
