"""Tests for admin router observability metrics and structured logging."""

from __future__ import annotations

import logging
import os
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import main as app_main  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.models import User  # noqa: E402
from app.observability import (  # noqa: E402
    ADMIN_OPERATION_DURATION_SECONDS,
    ADMIN_OPERATIONS_TOTAL,
)

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TEST_SESSION_LOCAL = sessionmaker(bind=TEST_ENGINE)


def _override_db():
    db = TEST_SESSION_LOCAL()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client():
    prev = app_main.app.dependency_overrides.get(get_db)
    app_main.app.dependency_overrides[get_db] = _override_db
    with TestClient(app_main.app, raise_server_exceptions=False) as test_client:
        yield test_client
    if prev is None:
        app_main.app.dependency_overrides.pop(get_db, None)
    else:
        app_main.app.dependency_overrides[get_db] = prev


@pytest.fixture(autouse=True)
def _tables_and_rate_limit():
    app_main._request_counts.clear()
    Base.metadata.drop_all(bind=TEST_ENGINE)
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)
    app_main._request_counts.clear()


def _signup_admin(
    client: TestClient, email: str = "adminobs@example.com"
) -> tuple[dict[str, str], int]:
    res = client.post(
        "/auth/signup",
        json={"email": email, "password": "StrongPass123!"},
    )
    assert res.status_code == 200
    data = res.json()
    db = TEST_SESSION_LOCAL()
    try:
        user = db.get(User, data["user_id"])
        user.is_admin = True
        db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {data['access_token']}"}, data["user_id"]


def _signup_user(client: TestClient, email: str) -> int:
    res = client.post(
        "/auth/signup",
        json={"email": email, "password": "StrongPass123!"},
    )
    assert res.status_code == 200
    return res.json()["user_id"]


def _counter_value(operation: str, result: str) -> float:
    return ADMIN_OPERATIONS_TOTAL.labels(
        operation=operation,
        result=result,
    )._value.get()


def _duration_count(operation: str) -> float:
    for metric in ADMIN_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name == "qyverixai_admin_operation_duration_seconds_count"
                and sample.labels.get("operation") == operation
            ):
                return sample.value
    return 0.0


def test_admin_operations_expose_metrics_and_safe_logs(
    client: TestClient, monkeypatch, caplog
):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    headers, _ = _signup_admin(client, "admin_primary@example.com")
    target_id = _signup_user(client, "secret_member@example.com")

    before_list = _counter_value("list_audit_logs", "success")
    before_role = _counter_value("update_user_role", "success")
    before_delete = _counter_value("delete_user", "success")
    before_duration = _duration_count("update_user_role")

    with caplog.at_level(logging.INFO, logger="app.routers.admin"):
        assert (
            client.put(
                f"/admin/users/{target_id}/role",
                headers=headers,
                json={"is_admin": True},
            ).status_code
            == 200
        )
        assert client.get("/admin/audit-logs", headers=headers).status_code == 200
        assert (
            client.delete(f"/admin/users/{target_id}", headers=headers).status_code
            == 200
        )

    assert _counter_value("update_user_role", "success") == before_role + 1
    assert _counter_value("list_audit_logs", "success") == before_list + 1
    assert _counter_value("delete_user", "success") == before_delete + 1
    assert _duration_count("update_user_role") == before_duration + 1

    admin_logs = [rec for rec in caplog.records if rec.name == "app.routers.admin"]
    assert any(
        "admin_operation_completed operation=update_user_role" in rec.message
        and "duration_ms=" in rec.message
        for rec in admin_logs
    )
    assert all("secret_member@example.com" not in rec.message for rec in admin_logs)

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    assert "qyverixai_admin_operations_total" in metrics_res.text
    assert "qyverixai_admin_operation_duration_seconds" in metrics_res.text


def test_admin_rejected_not_found_and_db_error_metrics(client: TestClient, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    headers, admin_id = _signup_admin(client, "admin_err@example.com")
    target_id = _signup_user(client, "member_err@example.com")

    before_self = _counter_value("delete_user", "rejected")
    before_not_found = _counter_value("update_user_role", "not_found")
    before_db_error = _counter_value("update_user_role", "db_error")

    assert client.delete(f"/admin/users/{admin_id}", headers=headers).status_code == 400
    assert (
        client.put(
            "/admin/users/999999/role",
            headers=headers,
            json={"is_admin": True},
        ).status_code
        == 404
    )

    assert _counter_value("delete_user", "rejected") == before_self + 1
    assert _counter_value("update_user_role", "not_found") == before_not_found + 1

    original_commit = OrmSession.commit

    def _fail_commit(self, *args, **kwargs):
        raise OperationalError("COMMIT", {}, Exception("simulated admin DB outage"))

    monkeypatch.setattr(OrmSession, "commit", _fail_commit)

    res = client.put(
        f"/admin/users/{target_id}/role",
        headers=headers,
        json={"is_admin": True},
    )
    monkeypatch.setattr(OrmSession, "commit", original_commit)
    assert res.status_code == 503
    assert _counter_value("update_user_role", "db_error") == before_db_error + 1


def test_admin_metrics_disabled_skips_prometheus(client: TestClient, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    headers, _ = _signup_admin(client, "admin_off@example.com")

    before = _counter_value("list_audit_logs", "success")
    before_duration = _duration_count("list_audit_logs")

    res = client.get("/admin/audit-logs", headers=headers)
    assert res.status_code == 200
    assert _counter_value("list_audit_logs", "success") == before
    assert _duration_count("list_audit_logs") == before_duration
    assert client.get("/metrics").status_code == 404
