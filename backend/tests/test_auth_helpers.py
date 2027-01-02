"""Unit tests for shared helpers extracted in backend/app/routers/auth.py."""

from __future__ import annotations

import logging
import os
import sys
import time
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import observability  # noqa: E402
from app.database import Base  # noqa: E402
from app.models import User  # noqa: E402
from app.routers import auth as auth_router  # noqa: E402

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TEST_SESSION_LOCAL = sessionmaker(bind=TEST_ENGINE)


@pytest.fixture(autouse=True)
def _tables():
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


def test_normalize_email_strips_and_lowercases():
    assert auth_router._normalize_email("  Alice.Smith@Example.COM \n") == (
        "alice.smith@example.com"
    )


def test_find_user_by_email_returns_user_or_none():
    db = TEST_SESSION_LOCAL()
    try:
        user = User(email="lookup@example.com", password_hash="hashed")
        db.add(user)
        db.commit()

        found = auth_router._find_user_by_email(
            db,
            "lookup@example.com",
            operation="login",
            lookup_name="login",
            start_time=time.perf_counter(),
        )
        missing = auth_router._find_user_by_email(
            db,
            "absent@example.com",
            operation="login",
            lookup_name="login",
            start_time=time.perf_counter(),
        )
        assert found is not None
        assert found.email == "lookup@example.com"
        assert missing is None
    finally:
        db.close()


def test_find_user_by_email_maps_sql_error_to_503_and_metric(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = observability.AUTH_OPERATIONS_TOTAL.labels(
        operation="login", result="db_error"
    )._value.get()

    broken_db = SimpleNamespace(
        execute=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            OperationalError("SELECT", {}, Exception("simulated lookup outage"))
        )
    )
    with pytest.raises(HTTPException) as exc_info:
        auth_router._find_user_by_email(
            broken_db,
            "broken@example.com",
            operation="login",
            lookup_name="login",
            start_time=time.perf_counter(),
        )

    assert exc_info.value.status_code == 503
    after = observability.AUTH_OPERATIONS_TOTAL.labels(
        operation="login", result="db_error"
    )._value.get()
    assert after == before + 1


def test_issue_auth_response_records_metric_and_logs_safely(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = observability.AUTH_OPERATIONS_TOTAL.labels(
        operation="login", result="success"
    )._value.get()

    fake_user = SimpleNamespace(id=77, email="helper_secret@example.com")
    with caplog.at_level(logging.INFO, logger="app.routers.auth"):
        response = auth_router._issue_auth_response(
            fake_user,
            operation="login",
            start_time=time.perf_counter(),
        )

    assert response.user_id == 77
    assert response.email == "helper_secret@example.com"
    assert response.access_token
    after = observability.AUTH_OPERATIONS_TOTAL.labels(
        operation="login", result="success"
    )._value.get()
    assert after == before + 1
    assert any("auth_login_success user_id=77" in r.message for r in caplog.records)
    assert "helper_secret@example.com" not in caplog.text
