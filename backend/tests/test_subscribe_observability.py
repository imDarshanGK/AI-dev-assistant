"""Tests verifying that subscribe router increments observability counters."""

from __future__ import annotations

import logging

import pytest
from app import observability
from app.database import Base, get_db
from app.main import app as fastapi_app
from app.models import DigestSubscription
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# ── In-memory test database setup ─────────────────────────────────────────────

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


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(TEST_ENGINE)
    fastapi_app.dependency_overrides[get_db] = _override_db
    yield
    fastapi_app.dependency_overrides.clear()
    Base.metadata.drop_all(TEST_ENGINE)


client = TestClient(fastapi_app)


# ── Helper ────────────────────────────────────────────────────────────────────


def _get_token(email: str) -> str:
    client.post("/subscribe/", json={"email": email})
    db = TEST_SESSION_LOCAL()
    try:
        sub = (
            db.query(DigestSubscription)
            .filter(DigestSubscription.email == email.lower())
            .first()
        )
        return sub.unsubscribe_token
    finally:
        db.close()


def _counter_value(counter, **labels) -> float:
    return counter.labels(**labels)._value.get()


def _histogram_count(histogram, **labels) -> float:
    return sum(b.get() for b in histogram.labels(**labels)._buckets)


# ── Subscribe POST observability ──────────────────────────────────────────────


def test_subscribe_success_increments_counter():
    before = _counter_value(observability.SUBSCRIBE_ATTEMPTS_TOTAL, result="success")
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="subscribe",
        result="success",
    )
    client.post("/subscribe/", json={"email": "obs_success@example.com"})
    after = _counter_value(observability.SUBSCRIBE_ATTEMPTS_TOTAL, result="success")
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="subscribe",
        result="success",
    )
    assert after == before + 1
    assert after_dur == before_dur + 1


def test_subscribe_duplicate_increments_counter():
    email = "obs_duplicate@example.com"
    client.post("/subscribe/", json={"email": email})

    before = _counter_value(observability.SUBSCRIBE_ATTEMPTS_TOTAL, result="duplicate")
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="subscribe",
        result="duplicate",
    )
    client.post("/subscribe/", json={"email": email})
    after = _counter_value(observability.SUBSCRIBE_ATTEMPTS_TOTAL, result="duplicate")
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="subscribe",
        result="duplicate",
    )
    assert after == before + 1
    assert after_dur == before_dur + 1


def test_subscribe_reactivated_increments_counter():
    email = "obs_reactivate@example.com"
    token = _get_token(email)
    client.post("/subscribe/unsubscribe", json={"email": email, "token": token})

    before = _counter_value(
        observability.SUBSCRIBE_ATTEMPTS_TOTAL, result="reactivated"
    )
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="subscribe",
        result="reactivated",
    )
    client.post("/subscribe/", json={"email": email})
    after = _counter_value(observability.SUBSCRIBE_ATTEMPTS_TOTAL, result="reactivated")
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="subscribe",
        result="reactivated",
    )
    assert after == before + 1
    assert after_dur == before_dur + 1


# ── Unsubscribe POST observability ────────────────────────────────────────────


def test_unsubscribe_post_success_increments_counter():
    email = "obs_unsub_success@example.com"
    token = _get_token(email)

    before = _counter_value(
        observability.UNSUBSCRIBE_POST_ATTEMPTS_TOTAL, result="success"
    )
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_post",
        result="success",
    )
    client.post("/subscribe/unsubscribe", json={"email": email, "token": token})
    after = _counter_value(
        observability.UNSUBSCRIBE_POST_ATTEMPTS_TOTAL, result="success"
    )
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_post",
        result="success",
    )
    assert after == before + 1
    assert after_dur == before_dur + 1


def test_unsubscribe_post_not_found_increments_counter():
    before = _counter_value(
        observability.UNSUBSCRIBE_POST_ATTEMPTS_TOTAL, result="not_found"
    )
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_post",
        result="not_found",
    )
    client.post(
        "/subscribe/unsubscribe",
        json={"email": "ghost@example.com", "token": "anytoken"},
    )
    after = _counter_value(
        observability.UNSUBSCRIBE_POST_ATTEMPTS_TOTAL, result="not_found"
    )
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_post",
        result="not_found",
    )
    assert after == before + 1
    assert after_dur == before_dur + 1


def test_unsubscribe_post_invalid_token_increments_counter():
    email = "obs_wrong_token@example.com"
    client.post("/subscribe/", json={"email": email})

    before = _counter_value(
        observability.UNSUBSCRIBE_POST_ATTEMPTS_TOTAL, result="invalid_token"
    )
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_post",
        result="invalid_token",
    )
    client.post(
        "/subscribe/unsubscribe",
        json={"email": email, "token": "wrongtoken"},
    )
    after = _counter_value(
        observability.UNSUBSCRIBE_POST_ATTEMPTS_TOTAL, result="invalid_token"
    )
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_post",
        result="invalid_token",
    )
    assert after == before + 1
    assert after_dur == before_dur + 1


# ── Unsubscribe GET observability ─────────────────────────────────────────────


def test_unsubscribe_get_success_increments_counter():
    email = "obs_get_success@example.com"
    token = _get_token(email)

    before = _counter_value(
        observability.UNSUBSCRIBE_GET_ATTEMPTS_TOTAL, result="success"
    )
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_get",
        result="success",
    )
    client.get(f"/subscribe/unsubscribe?email={email}&token={token}")
    after = _counter_value(
        observability.UNSUBSCRIBE_GET_ATTEMPTS_TOTAL, result="success"
    )
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_get",
        result="success",
    )
    assert after == before + 1
    assert after_dur == before_dur + 1


def test_unsubscribe_get_not_found_increments_counter():
    before = _counter_value(
        observability.UNSUBSCRIBE_GET_ATTEMPTS_TOTAL, result="not_found"
    )
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_get",
        result="not_found",
    )
    client.get("/subscribe/unsubscribe?email=ghost@example.com&token=any")
    after = _counter_value(
        observability.UNSUBSCRIBE_GET_ATTEMPTS_TOTAL, result="not_found"
    )
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_get",
        result="not_found",
    )
    assert after == before + 1
    assert after_dur == before_dur + 1


def test_unsubscribe_get_invalid_token_increments_counter():
    email = "obs_get_wrong_token@example.com"
    client.post("/subscribe/", json={"email": email})

    before = _counter_value(
        observability.UNSUBSCRIBE_GET_ATTEMPTS_TOTAL, result="invalid_token"
    )
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_get",
        result="invalid_token",
    )
    client.get(f"/subscribe/unsubscribe?email={email}&token=wrongtoken")
    after = _counter_value(
        observability.UNSUBSCRIBE_GET_ATTEMPTS_TOTAL, result="invalid_token"
    )
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="unsubscribe_get",
        result="invalid_token",
    )
    assert after == before + 1
    assert after_dur == before_dur + 1


def test_subscribe_db_error_rolls_back_and_records_metrics(monkeypatch, caplog):
    def _fail_commit(self):
        raise SQLAlchemyError("db fail")

    monkeypatch.setattr("sqlalchemy.orm.Session.commit", _fail_commit)

    before_err = _counter_value(
        observability.SUBSCRIBE_ATTEMPTS_TOTAL, result="db_error"
    )
    before_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="subscribe",
        result="error",
    )

    with caplog.at_level(logging.ERROR):
        response = client.post("/subscribe/", json={"email": "dberror@example.com"})

    after_err = _counter_value(
        observability.SUBSCRIBE_ATTEMPTS_TOTAL, result="db_error"
    )
    after_dur = _histogram_count(
        observability.SUBSCRIBE_OPERATION_DURATION_SECONDS,
        operation="subscribe",
        result="error",
    )

    assert response.status_code == 503
    assert after_err == before_err + 1
    assert after_dur == before_dur + 1
    assert "subscribe_db_operation_failed" in caplog.text
    assert "dberror@example.com" not in caplog.text


def test_logs_do_not_contain_pii(caplog):
    email = "pii_check@example.com"
    wrong_token = "secret_wrong_token"

    with caplog.at_level(logging.INFO):
        token = _get_token(email)
        client.post(
            "/subscribe/unsubscribe",
            json={"email": email, "token": wrong_token},
        )
        client.post(
            "/subscribe/unsubscribe",
            json={"email": email, "token": token},
        )

    assert email not in caplog.text
    assert token not in caplog.text
    assert wrong_token not in caplog.text
