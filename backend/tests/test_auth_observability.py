"""Tests for auth router observability metrics and safe logging."""

from __future__ import annotations

import logging

import pytest
from app import observability
from app.database import Base, get_db
from app.main import app as fastapi_app
from app.models import User
from app.token_denylist import token_denylist
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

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
    prev = fastapi_app.dependency_overrides.get(get_db)
    fastapi_app.dependency_overrides[get_db] = _override_db
    with TestClient(fastapi_app) as test_client:
        yield test_client
    if prev is None:
        fastapi_app.dependency_overrides.pop(get_db, None)
    else:
        fastapi_app.dependency_overrides[get_db] = prev


@pytest.fixture(autouse=True)
def _tables_and_denylist():
    token_denylist.clear()
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)
    token_denylist.clear()


def _counter_value(operation: str, result: str) -> float:
    return observability.AUTH_OPERATIONS_TOTAL.labels(
        operation=operation, result=result
    )._value.get()


def _duration_count(operation: str) -> float:
    for metric in observability.AUTH_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name == "qyverixai_auth_operation_duration_seconds_count"
                and sample.labels.get("operation") == operation
            ):
                return sample.value
    return 0.0


def test_auth_endpoints_record_metrics_and_safe_logs(client, monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    secret_email = "auth-obs-user@example.com"
    secret_password = "StrongObsPassword123!"

    before_signup_ok = _counter_value("signup", "success")
    before_signup_conflict = _counter_value("signup", "conflict")
    before_login_ok = _counter_value("login", "success")
    before_login_bad = _counter_value("login", "invalid_credentials")
    before_login_pending = _counter_value("login", "pending_deletion")
    before_me = _counter_value("me", "success")
    before_logout = _counter_value("logout", "revoked")
    before_signup_dur = _duration_count("signup")

    with caplog.at_level(logging.INFO, logger="app.routers.auth"):
        # Signup success and duplicate conflict
        signup_resp = client.post(
            "/auth/signup",
            json={"email": secret_email, "password": secret_password},
        )
        assert signup_resp.status_code == 200
        token = signup_resp.json()["access_token"]

        dup_resp = client.post(
            "/auth/signup",
            json={"email": secret_email, "password": secret_password},
        )
        assert dup_resp.status_code == 409

        # Invalid login and valid login
        bad_login = client.post(
            "/auth/login",
            json={"email": secret_email, "password": "WrongPassword999!"},
        )
        assert bad_login.status_code == 401

        good_login = client.post(
            "/auth/login",
            json={"email": secret_email, "password": secret_password},
        )
        assert good_login.status_code == 200

        # /auth/me and /auth/logout
        headers = {"Authorization": f"Bearer {token}"}
        assert client.get("/auth/me", headers=headers).status_code == 200
        assert client.post("/auth/logout", headers=headers).status_code == 200

        # Pending deletion block on login
        db = TEST_SESSION_LOCAL()
        try:
            user = db.execute(
                select(User).where(User.email == secret_email)
            ).scalar_one()
            user.deletion_status = "pending_deletion"
            db.commit()
        finally:
            db.close()

        pending_resp = client.post(
            "/auth/login",
            json={"email": secret_email, "password": secret_password},
        )
        assert pending_resp.status_code == 401

    assert _counter_value("signup", "success") == before_signup_ok + 1
    assert _counter_value("signup", "conflict") == before_signup_conflict + 1
    assert _counter_value("login", "success") == before_login_ok + 1
    assert _counter_value("login", "invalid_credentials") == before_login_bad + 1
    assert _counter_value("login", "pending_deletion") == before_login_pending + 1
    assert _counter_value("me", "success") == before_me + 1
    assert _counter_value("logout", "revoked") == before_logout + 1
    assert _duration_count("signup") == before_signup_dur + 2

    log_messages = [rec.message for rec in caplog.records]
    assert any("auth_signup_success" in msg for msg in log_messages)
    assert any("auth_signup_conflict" in msg for msg in log_messages)
    assert any(
        "auth_login_failed reason=invalid_credentials" in msg for msg in log_messages
    )
    assert any(
        "auth_login_failed reason=pending_deletion" in msg for msg in log_messages
    )
    assert any("auth_logout" in msg for msg in log_messages)
    assert all(secret_password not in msg for msg in log_messages)
    assert all(secret_email not in msg for msg in log_messages)
    assert all(token not in msg for msg in log_messages)

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "qyverixai_auth_operations_total" in metrics_resp.text
    assert "qyverixai_auth_operation_duration_seconds" in metrics_resp.text


def test_auth_observability_respects_metrics_disabled(client, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    before = _counter_value("signup", "success")

    resp = client.post(
        "/auth/signup",
        json={"email": "auth-disabled@example.com", "password": "StrongPass123!"},
    )
    assert resp.status_code == 200
    assert _counter_value("signup", "success") == before
