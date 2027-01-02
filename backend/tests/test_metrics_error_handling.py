"""Error-handling tests for the /metrics router."""

from __future__ import annotations

import logging
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import main as app_main  # noqa: E402
from app.routers import metrics as metrics_router  # noqa: E402

client = TestClient(app_main.app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _reset_env(monkeypatch):
    app_main._request_counts.clear()
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.delenv("METRICS_AUTH_TOKEN", raising=False)
    yield
    app_main._request_counts.clear()


def test_metrics_timeout_returns_504_without_leaking_details(monkeypatch, caplog):
    def _timed_out():
        raise TimeoutError("INTERNAL_COLLECTOR_SOCKET /var/run/metrics.sock")

    monkeypatch.setattr(metrics_router, "render_metrics", _timed_out)

    with caplog.at_level(logging.ERROR, logger="app.routers.metrics"):
        res = client.get("/metrics")

    assert res.status_code == 504
    assert res.json() == {"detail": "Metrics collection timed out."}
    assert "INTERNAL_COLLECTOR_SOCKET" not in res.text
    assert "INTERNAL_COLLECTOR_SOCKET" not in caplog.text
    assert any(
        "metrics_collection_timed_out error_type=TimeoutError" in r.message
        for r in caplog.records
    )


@pytest.mark.parametrize(
    "exc",
    [
        OSError("INTERNAL_MULTIPROC_DIR /var/lib/prom/missing"),
        ValueError("CORRUPT_PROM_MMAP_FILE /tmp/counter_1.db"),
    ],
)
def test_metrics_storage_error_returns_clean_503(monkeypatch, caplog, exc):
    def _storage_err():
        raise exc

    monkeypatch.setattr(metrics_router, "render_metrics", _storage_err)

    with caplog.at_level(logging.ERROR, logger="app.routers.metrics"):
        res = client.get("/metrics")

    assert res.status_code == 503
    assert res.json() == {"detail": "Metrics storage is temporarily unavailable."}
    assert "/var/lib/prom" not in res.text
    assert "/tmp/counter_1.db" not in res.text
    assert any(
        f"metrics_storage_unavailable error_type={type(exc).__name__}" in r.message
        for r in caplog.records
    )


def test_metrics_unexpected_error_returns_clean_500(monkeypatch, caplog):
    def _boom():
        raise RuntimeError("SECRET_COLLECTOR_DSN postgres://internal")

    monkeypatch.setattr(metrics_router, "render_metrics", _boom)

    with caplog.at_level(logging.ERROR, logger="app.routers.metrics"):
        res = client.get("/metrics")

    assert res.status_code == 500
    assert res.json() == {"detail": "Failed to collect metrics."}
    assert "SECRET_COLLECTOR_DSN" not in res.text
    assert any(
        "metrics_collection_failed error_type=RuntimeError" in r.message
        for r in caplog.records
    )


@pytest.mark.parametrize(
    "bad_return",
    [
        (None, "text/plain"),
        (b"ok", ""),
        "not-a-tuple",
    ],
)
def test_metrics_invalid_render_shape_returns_clean_500(
    monkeypatch, caplog, bad_return
):
    monkeypatch.setattr(metrics_router, "render_metrics", lambda: bad_return)

    with caplog.at_level(logging.ERROR, logger="app.routers.metrics"):
        res = client.get("/metrics")

    assert res.status_code == 500
    assert res.json() == {"detail": "Failed to collect metrics."}


def test_metrics_auth_rejection_logs_warning_without_token_leak(monkeypatch, caplog):
    secret_token = "SUPER_SECRET_METRICS_TOKEN"
    bad_token = "WRONG_SECRET_PROVIDED"
    monkeypatch.setenv("METRICS_AUTH_TOKEN", secret_token)

    with caplog.at_level(logging.WARNING, logger="app.routers.metrics"):
        missing_res = client.get("/metrics")
        bad_res = client.get(
            "/metrics",
            headers={"Authorization": f"Bearer {bad_token}"},
        )

    assert missing_res.status_code == 401
    assert bad_res.status_code == 401
    assert any(
        "metrics_auth_rejected reason=missing_bearer_token" in r.message
        for r in caplog.records
    )
    assert any(
        "metrics_auth_rejected reason=invalid_token" in r.message
        for r in caplog.records
    )
    assert secret_token not in caplog.text
    assert bad_token not in caplog.text
