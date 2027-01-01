"""Tests for share router observability metrics and structured logging."""

from __future__ import annotations

import logging
import os
import sys
from datetime import UTC, datetime, timedelta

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
from app.models import SharedSnippet  # noqa: E402
from app.observability import (  # noqa: E402
    SHARE_OPERATION_DURATION_SECONDS,
    SHARE_OPERATIONS_TOTAL,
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
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)
    app_main._request_counts.clear()


def _signup_headers(client: TestClient, email: str) -> dict[str, str]:
    res = client.post(
        "/auth/signup",
        json={"email": email, "password": "StrongPass123!"},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _counter_value(operation: str, result: str) -> float:
    return SHARE_OPERATIONS_TOTAL.labels(
        operation=operation,
        result=result,
    )._value.get()


def _duration_count(operation: str) -> float:
    for metric in SHARE_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name == "qyverixai_share_operation_duration_seconds_count"
                and sample.labels.get("operation") == operation
            ):
                return sample.value
    return 0.0


def test_share_crud_exposes_metrics_and_safe_logs(
    client: TestClient, monkeypatch, caplog
):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    headers = _signup_headers(client, "shareobs1@example.com")

    before_create = _counter_value("create_share", "success")
    before_get = _counter_value("get_share", "success")
    before_delete = _counter_value("delete_share", "success")
    before_duration = _duration_count("create_share")

    with caplog.at_level(logging.INFO, logger="app.routers.share"):
        create_res = client.post(
            "/share/",
            headers=headers,
            json={
                "code": "SECRET_SHARED_SNIPPET = 42\n",
                "result": {"score": 95},
            },
        )
        assert create_res.status_code == 200
        token = create_res.json()["id"]

        assert client.get(f"/share/{token}").status_code == 200
        assert client.delete(f"/share/{token}", headers=headers).status_code == 204

    assert _counter_value("create_share", "success") == before_create + 1
    assert _counter_value("get_share", "success") == before_get + 1
    assert _counter_value("delete_share", "success") == before_delete + 1
    assert _duration_count("create_share") == before_duration + 1

    share_logs = [rec for rec in caplog.records if rec.name == "app.routers.share"]
    assert any(
        "share_operation_completed operation=create_share result=success duration_ms="
        in rec.message
        for rec in share_logs
    )
    assert all("SECRET_SHARED_SNIPPET" not in rec.message for rec in share_logs)
    assert all(token not in rec.message for rec in share_logs)

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    assert "qyverixai_share_operations_total" in metrics_res.text
    assert "qyverixai_share_operation_duration_seconds" in metrics_res.text


def test_share_failure_outcomes_record_distinct_labels(client: TestClient, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    owner_headers = _signup_headers(client, "shareobs_owner@example.com")
    other_headers = _signup_headers(client, "shareobs_other@example.com")

    create_res = client.post(
        "/share/",
        headers=owner_headers,
        json={"code": "x = 1", "result": {"ok": True}},
    )
    assert create_res.status_code == 200
    owned_token = create_res.json()["id"]

    db = TEST_SESSION_LOCAL()
    db.add(
        SharedSnippet(
            token="expobs123",
            code="x = 2",
            result_json='{"ok": true}',
            created_at=datetime.now(UTC) - timedelta(days=8),
        )
    )
    db.commit()
    db.close()

    before_validation = _counter_value("create_share", "validation_error")
    before_not_found = _counter_value("get_share", "not_found")
    before_expired = _counter_value("get_share", "expired")
    before_forbidden = _counter_value("delete_share", "forbidden")

    assert (
        client.post(
            "/share/",
            headers=owner_headers,
            json={"code": "   ", "result": {"ok": True}},
        ).status_code
        == 422
    )
    assert client.get("/share/missing_token_123").status_code == 404
    assert client.get("/share/expobs123").status_code == 404
    assert (
        client.delete(f"/share/{owned_token}", headers=other_headers).status_code == 403
    )

    assert _counter_value("create_share", "validation_error") == before_validation + 1
    assert _counter_value("get_share", "not_found") == before_not_found + 1
    assert _counter_value("get_share", "expired") == before_expired + 1
    assert _counter_value("delete_share", "forbidden") == before_forbidden + 1


def test_share_db_error_records_db_error_metric(client: TestClient, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    headers = _signup_headers(client, "shareobs_db@example.com")
    before_db_error = _counter_value("create_share", "db_error")

    original_commit = OrmSession.commit
    attempts = {"count": 0}

    def _fail_next_commit(self, *args, **kwargs):
        attempts["count"] += 1
        if attempts["count"] >= 1:
            raise OperationalError(
                "COMMIT", {}, Exception("simulated share DB failure")
            )
        return original_commit(self, *args, **kwargs)

    monkeypatch.setattr(OrmSession, "commit", _fail_next_commit)

    res = client.post(
        "/share/",
        headers=headers,
        json={"code": "x = 1", "result": {"ok": True}},
    )
    assert res.status_code == 503
    assert _counter_value("create_share", "db_error") == before_db_error + 1


def test_share_metrics_disabled_skips_prometheus(client: TestClient, monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    headers = _signup_headers(client, "shareobs_off@example.com")

    before = _counter_value("create_share", "success")
    before_duration = _duration_count("create_share")

    res = client.post(
        "/share/",
        headers=headers,
        json={"code": "x = 1", "result": {"ok": True}},
    )
    assert res.status_code == 200
    assert _counter_value("create_share", "success") == before
    assert _duration_count("create_share") == before_duration
    assert client.get("/metrics").status_code == 404
