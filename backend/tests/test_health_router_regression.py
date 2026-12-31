"""Regression tests for the health router (``/healthz/*``).

Covers gaps not exercised by ``test_health_metrics.py`` or
``test_health_input_validation.py``:
* Liveness probe stays healthy and never touches the database.
* ``_check_database()`` executes ``SELECT 1`` and returns timing on success.
* Readiness probe sanitizes real exceptions raised by ``engine.connect()``.
* Readiness probe omits the ``error`` key when there is no error text and
  rounds ``elapsed_ms`` to two decimal places.
* ``GET /healthz/log-levels`` returns effective levels including env overrides.
* ``GET /healthz/log-levels`` is excluded from the OpenAPI schema while the
  public liveness and readiness probes are present.
"""

from __future__ import annotations

import logging
import os
import sys
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

# Ensure the app package resolves the same way as the rest of the test suite.
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import observability  # noqa: E402
from app.logging_config import COMPONENT_LOGGER_MAP  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import health  # noqa: E402

client = TestClient(app)

_VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}


# ── Liveness isolation ────────────────────────────────────────────────────────
def test_liveness_does_not_touch_database_when_db_is_down():
    """Protects the liveness invariant: Kubernetes restarts pods if /healthz/live
    fails, so it must return 200 without ever touching the database."""
    with patch.object(
        health.engine, "connect", side_effect=RuntimeError("db down")
    ) as mock_connect:
        response = client.get("/healthz/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    mock_connect.assert_not_called()


# ── _check_database helper ────────────────────────────────────────────────────
def test_check_database_executes_select_one_on_success():
    """Protects the real _check_database() happy path by verifying it opens a
    connection context manager, runs SELECT 1, and reports non-negative timing."""
    mock_conn = MagicMock()
    mock_connect = MagicMock()
    mock_connect.return_value.__enter__.return_value = mock_conn
    mock_connect.return_value.__exit__.return_value = False

    with patch.object(health.engine, "connect", mock_connect):
        ok, error, elapsed_ms = health._check_database()

    assert ok is True
    assert error is None
    assert isinstance(elapsed_ms, float)
    assert elapsed_ms >= 0.0
    mock_connect.assert_called_once()
    mock_conn.execute.assert_called_once()
    executed_query = mock_conn.execute.call_args.args[0]
    assert str(executed_query) == "SELECT 1"


# ── Readiness end-to-end failure sanitization ─────────────────────────────────
def test_readiness_sanitizes_real_engine_failure():
    """Protects the real _check_database() -> _sanitize_db_error() -> 503
    pipeline by failing engine.connect() directly instead of mocking
    _check_database()."""
    raw_error = RuntimeError("x" * 250 + "\nsecond line with secret=hunter2")

    with patch.object(health.engine, "connect", side_effect=raw_error):
        response = client.get("/healthz/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"

    db_check = body["checks"]["database"]
    assert db_check["ok"] is False
    assert isinstance(db_check["elapsed_ms"], (int, float))
    assert db_check["elapsed_ms"] >= 0

    error = db_check["error"]
    assert error.startswith("RuntimeError: ")
    assert "\n" not in error
    assert "secret=hunter2" not in error
    assert len(error) == health._MAX_DB_ERROR_LENGTH
    assert error.endswith("…")


# ── Readiness payload contract ────────────────────────────────────────────────
def test_readiness_omits_error_key_and_rounds_elapsed_ms():
    """Protects the readiness JSON shape: omit 'error' whenever error detail is
    None (on both 200 and 503) and round elapsed_ms to two decimal places."""
    with patch.object(health, "_check_database", return_value=(True, None, 1.236)):
        ok_response = client.get("/healthz/ready")

    assert ok_response.status_code == 200
    ok_body = ok_response.json()
    assert ok_body["status"] == "ok"
    ok_db_check = ok_body["checks"]["database"]
    assert ok_db_check["ok"] is True
    assert ok_db_check["elapsed_ms"] == 1.24
    assert "error" not in ok_db_check

    with patch.object(health, "_check_database", return_value=(False, None, 2.504)):
        fail_response = client.get("/healthz/ready")

    assert fail_response.status_code == 503
    fail_body = fail_response.json()
    assert fail_body["status"] == "degraded"
    fail_db_check = fail_body["checks"]["database"]
    assert fail_db_check["ok"] is False
    assert fail_db_check["elapsed_ms"] == 2.5
    assert "error" not in fail_db_check


# ── Logging diagnostics endpoint ──────────────────────────────────────────────
def test_log_levels_endpoint_returns_effective_levels_with_override(monkeypatch):
    """Protects the /healthz/log-levels HTTP route so it exposes every known
    component with valid levels and reflects LOG_LEVEL_<COMPONENT> overrides."""
    monkeypatch.setenv("LOG_LEVEL_SCHEDULER", "DEBUG")

    response = client.get("/healthz/log-levels")

    assert response.status_code == 200
    body = response.json()
    assert set(body.keys()) == set(COMPONENT_LOGGER_MAP.keys())
    assert all(level in _VALID_LOG_LEVELS for level in body.values())
    assert body["scheduler"] == "DEBUG"


# ── OpenAPI schema visibility ─────────────────────────────────────────────────
def test_log_levels_excluded_from_openapi_schema():
    """Protects OpenAPI visibility: public liveness and readiness probes stay
    documented while the internal diagnostic /healthz/log-levels route stays
    hidden (include_in_schema=False)."""
    response = client.get("/openapi.json")

    assert response.status_code == 200
    paths = response.json()["paths"]
    assert "/healthz/live" in paths
    assert "/healthz/ready" in paths
    assert "/healthz/log-levels" not in paths


# ── Probe observation failure semantics ───────────────────────────────────────
def test_log_levels_unexpected_error_does_not_record_ok_probe(monkeypatch, caplog):
    """Unhandled exceptions must propagate without recording a successful probe."""
    monkeypatch.setenv("METRICS_ENABLED", "true")
    ok_before = observability.HEALTH_CHECK_OPERATIONS_TOTAL.labels(
        probe="log_levels", status="ok"
    )._value.get()

    with (
        caplog.at_level(logging.DEBUG, logger="app.routers.health"),
        patch.object(health, "get_effective_levels", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError, match="boom"),
    ):
        client.get("/healthz/log-levels")

    ok_after = observability.HEALTH_CHECK_OPERATIONS_TOTAL.labels(
        probe="log_levels", status="ok"
    )._value.get()
    assert ok_after == ok_before
    assert not any(
        "health_probe_completed probe=log_levels" in rec.message
        for rec in caplog.records
    )


def test_readiness_degraded_without_colon_uses_fallback_error_type(monkeypatch, caplog):
    """Degraded checks without a 'Type: detail' prefix fall back cleanly."""
    monkeypatch.setenv("METRICS_ENABLED", "true")
    deg_before = observability.HEALTH_CHECK_OPERATIONS_TOTAL.labels(
        probe="ready", status="degraded"
    )._value.get()

    with (
        caplog.at_level(logging.WARNING, logger="app.routers.health"),
        patch.object(
            health,
            "_check_database",
            return_value=(False, "connection dropped", 3.456),
        ),
    ):
        response = client.get("/healthz/ready")

    assert response.status_code == 503
    db_check = response.json()["checks"]["database"]
    assert db_check["ok"] is False
    assert db_check["elapsed_ms"] == 3.46
    assert db_check["error"] == "connection dropped"
    deg_after = observability.HEALTH_CHECK_OPERATIONS_TOTAL.labels(
        probe="ready", status="degraded"
    )._value.get()
    assert deg_after == deg_before + 1
    assert any(
        "health_probe_degraded probe=ready dependency=database "
        "error_type=database_check_failed" in rec.message
        for rec in caplog.records
    )
