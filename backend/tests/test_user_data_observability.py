"""Tests verifying that the user data router increments observability counters
and that self-service account deletion is recorded in the shared admin audit
log (in addition to the existing UserDataPurgeAudit record)."""

from __future__ import annotations

import logging

import pytest
from app import observability
from app.database import Base, get_db
from app.main import app as fastapi_app
from app.models import AuditLog
from app.services.user_deletion import CONFIRMATION_PHRASE
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as OrmSession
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
    previous_override = fastapi_app.dependency_overrides.get(get_db)
    fastapi_app.dependency_overrides[get_db] = _override_db

    with TestClient(fastapi_app) as test_client:
        yield test_client

    if previous_override is None:
        fastapi_app.dependency_overrides.pop(get_db, None)
    else:
        fastapi_app.dependency_overrides[get_db] = previous_override


@pytest.fixture(autouse=True)
def _recreate_tables():
    Base.metadata.drop_all(bind=TEST_ENGINE)
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


def _signup(
    client: TestClient, email: str, password: str = "StrongPass123!"
) -> dict[str, str]:
    response = client.post("/auth/signup", json={"email": email, "password": password})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _counter_value(counter, **labels) -> float:
    return counter.labels(**labels)._value.get()


def _duration_count(resource: str, operation: str) -> float:
    for metric in observability.USER_DATA_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name == "qyverixai_user_data_operation_duration_seconds_count"
                and sample.labels.get("resource") == resource
                and sample.labels.get("operation") == operation
            ):
                return sample.value
    return 0.0


def _audit_actions(action: str) -> list[AuditLog]:
    db = TEST_SESSION_LOCAL()
    try:
        return (
            db.execute(select(AuditLog).where(AuditLog.action == action))
            .scalars()
            .all()
        )
    finally:
        db.close()


# ── Purge observability ───────────────────────────────────────────────────────


def test_purge_success_increments_counter_and_writes_audit_log(client: TestClient):
    headers = _signup(client, "obs_purge_success@example.com")

    before = _counter_value(
        observability.USER_DATA_PURGE_ATTEMPTS_TOTAL, result="scheduled"
    )
    response = client.post(
        "/user/data-purge", headers=headers, json={"confirmation": CONFIRMATION_PHRASE}
    )
    after = _counter_value(
        observability.USER_DATA_PURGE_ATTEMPTS_TOTAL, result="scheduled"
    )

    assert response.status_code == 200
    assert after == before + 1

    entries = _audit_actions("user.self_delete")
    assert len(entries) == 1
    assert entries[0].target_type == "user"


def test_purge_invalid_confirmation_increments_counter_without_audit(
    client: TestClient,
):
    headers = _signup(client, "obs_purge_invalid@example.com")

    before = _counter_value(
        observability.USER_DATA_PURGE_ATTEMPTS_TOTAL, result="invalid_confirmation"
    )
    response = client.post(
        "/user/data-purge", headers=headers, json={"confirmation": "wrong phrase"}
    )
    after = _counter_value(
        observability.USER_DATA_PURGE_ATTEMPTS_TOTAL, result="invalid_confirmation"
    )

    assert response.status_code == 400
    assert after == before + 1
    assert _audit_actions("user.self_delete") == []


# ── History observability ─────────────────────────────────────────────────────


def test_history_create_increments_counter(client: TestClient):
    headers = _signup(client, "obs_history_create@example.com")

    before = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="create",
        result="success",
    )
    client.post(
        "/user/history",
        headers=headers,
        json={"action": "debugging", "code": "print(1)", "result_json": "{}"},
    )
    after = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="create",
        result="success",
    )
    assert after == before + 1


def test_history_delete_not_found_increments_counter(client: TestClient):
    headers = _signup(client, "obs_history_delete_missing@example.com")

    before = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="delete",
        result="not_found",
    )
    response = client.delete("/user/history/999999", headers=headers)
    after = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="delete",
        result="not_found",
    )

    assert response.status_code == 404
    assert after == before + 1


def test_history_delete_success_increments_counter(client: TestClient):
    headers = _signup(client, "obs_history_delete_success@example.com")
    created = client.post(
        "/user/history",
        headers=headers,
        json={"action": "debugging", "code": "print(1)", "result_json": "{}"},
    ).json()

    before = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="delete",
        result="success",
    )
    response = client.delete(f"/user/history/{created['id']}", headers=headers)
    after = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="delete",
        result="success",
    )

    assert response.status_code == 200
    assert after == before + 1


def test_history_clear_increments_counter(client: TestClient):
    headers = _signup(client, "obs_history_clear@example.com")
    client.post(
        "/user/history",
        headers=headers,
        json={"action": "debugging", "code": "print(1)", "result_json": "{}"},
    )

    before = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="clear",
        result="success",
    )
    response = client.delete("/user/history", headers=headers)
    after = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="clear",
        result="success",
    )

    assert response.status_code == 200
    assert after == before + 1


# ── Favorite observability ─────────────────────────────────────────────────────


def test_favorite_create_increments_counter(client: TestClient):
    headers = _signup(client, "obs_favorite_create@example.com")

    before = _counter_value(
        observability.USER_DATA_FAVORITE_OPERATIONS_TOTAL,
        operation="create",
        result="success",
    )
    client.post(
        "/user/favorites",
        headers=headers,
        json={
            "title": "Saved",
            "action": "debugging",
            "code": "print(1)",
            "result_json": "{}",
        },
    )
    after = _counter_value(
        observability.USER_DATA_FAVORITE_OPERATIONS_TOTAL,
        operation="create",
        result="success",
    )
    assert after == before + 1


def test_favorite_delete_not_found_increments_counter(client: TestClient):
    headers = _signup(client, "obs_favorite_delete_missing@example.com")

    before = _counter_value(
        observability.USER_DATA_FAVORITE_OPERATIONS_TOTAL,
        operation="delete",
        result="not_found",
    )
    response = client.delete("/user/favorites/999999", headers=headers)
    after = _counter_value(
        observability.USER_DATA_FAVORITE_OPERATIONS_TOTAL,
        operation="delete",
        result="not_found",
    )

    assert response.status_code == 404
    assert after == before + 1


def test_favorite_clear_increments_counter(client: TestClient):
    headers = _signup(client, "obs_favorite_clear@example.com")
    client.post(
        "/user/favorites",
        headers=headers,
        json={
            "title": "Saved",
            "action": "debugging",
            "code": "print(1)",
            "result_json": "{}",
        },
    )

    before = _counter_value(
        observability.USER_DATA_FAVORITE_OPERATIONS_TOTAL,
        operation="clear",
        result="success",
    )
    response = client.delete("/user/favorites", headers=headers)
    after = _counter_value(
        observability.USER_DATA_FAVORITE_OPERATIONS_TOTAL,
        operation="clear",
        result="success",
    )

    assert response.status_code == 200
    assert after == before + 1


# ── Duration histograms, list/preview, failure patterns & structured logs ─────


def test_list_history_and_favorites_record_metrics_duration_and_logs(
    client: TestClient, caplog
):
    headers = _signup(client, "obs_list@example.com")

    before_hist_count = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="list",
        result="success",
    )
    before_hist_dur = _duration_count("history", "list")
    before_fav_count = _counter_value(
        observability.USER_DATA_FAVORITE_OPERATIONS_TOTAL,
        operation="list",
        result="success",
    )
    before_fav_dur = _duration_count("favorites", "list")

    with caplog.at_level(logging.INFO, logger="app.routers.user_data"):
        hist_resp = client.get("/user/history", headers=headers)
        fav_resp = client.get("/user/favorites", headers=headers)

    assert hist_resp.status_code == 200
    assert fav_resp.status_code == 200
    assert (
        _counter_value(
            observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
            operation="list",
            result="success",
        )
        == before_hist_count + 1
    )
    assert _duration_count("history", "list") == before_hist_dur + 1
    assert (
        _counter_value(
            observability.USER_DATA_FAVORITE_OPERATIONS_TOTAL,
            operation="list",
            result="success",
        )
        == before_fav_count + 1
    )
    assert _duration_count("favorites", "list") == before_fav_dur + 1
    assert any(
        "user_history_listed" in rec.message and "duration_ms=" in rec.message
        for rec in caplog.records
    )
    assert any(
        "user_favorites_listed" in rec.message and "duration_ms=" in rec.message
        for rec in caplog.records
    )


def test_purge_preview_records_duration_and_log(client: TestClient, caplog):
    headers = _signup(client, "obs_preview@example.com")
    before_dur = _duration_count("purge", "preview")

    with caplog.at_level(logging.INFO, logger="app.routers.user_data"):
        resp = client.get("/user/data-purge/preview", headers=headers)

    assert resp.status_code == 200
    assert _duration_count("purge", "preview") == before_dur + 1
    assert any(
        "user_data_purge_previewed" in rec.message and "duration_ms=" in rec.message
        for rec in caplog.records
    )


def test_validation_and_db_failures_record_failure_metrics_and_logs(
    client: TestClient, monkeypatch, caplog
):
    headers = _signup(client, "obs_failures@example.com")

    before_val = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="create",
        result="validation_error",
    )
    before_purge_invalid = _counter_value(
        observability.USER_DATA_PURGE_ATTEMPTS_TOTAL,
        result="invalid_confirmation",
    )
    before_db_err = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="create",
        result="db_error",
    )

    with caplog.at_level(logging.WARNING, logger="app.routers.user_data"):
        bad_hist = client.post(
            "/user/history",
            headers=headers,
            json={"action": "   ", "code": "print(1)", "result_json": "{}"},
        )
        empty_purge = client.post(
            "/user/data-purge",
            headers=headers,
            json={"confirmation": "   "},
        )

    assert bad_hist.status_code == 422
    assert empty_purge.status_code == 422
    assert (
        _counter_value(
            observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
            operation="create",
            result="validation_error",
        )
        == before_val + 1
    )
    assert (
        _counter_value(
            observability.USER_DATA_PURGE_ATTEMPTS_TOTAL,
            result="invalid_confirmation",
        )
        == before_purge_invalid + 1
    )
    assert any(
        "user_data_operation_rejected" in rec.message and "duration_ms=" in rec.message
        for rec in caplog.records
    )

    def _failing_commit(self, *args, **kwargs):
        raise OperationalError("COMMIT", {}, Exception("simulated db outage"))

    monkeypatch.setattr(OrmSession, "commit", _failing_commit, raising=True)
    db_err_resp = client.post(
        "/user/history",
        headers=headers,
        json={"action": "debugging", "code": "print(1)", "result_json": "{}"},
    )
    assert db_err_resp.status_code == 503
    assert (
        _counter_value(
            observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
            operation="create",
            result="db_error",
        )
        == before_db_err + 1
    )


def test_metrics_disabled_skips_user_data_metrics(client: TestClient, monkeypatch):
    headers = _signup(client, "obs_disabled@example.com")
    monkeypatch.setenv("METRICS_ENABLED", "false")

    before_count = _counter_value(
        observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
        operation="list",
        result="success",
    )
    before_dur = _duration_count("history", "list")

    resp = client.get("/user/history", headers=headers)
    assert resp.status_code == 200
    assert (
        _counter_value(
            observability.USER_DATA_HISTORY_OPERATIONS_TOTAL,
            operation="list",
            result="success",
        )
        == before_count
    )
    assert _duration_count("history", "list") == before_dur
