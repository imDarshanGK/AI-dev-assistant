"""Observability tests for /metrics scrape metrics and structured logging."""

from __future__ import annotations

import logging
import os
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import observability  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import metrics as metrics_router  # noqa: E402

client = TestClient(app, raise_server_exceptions=False)


def _counter_value(status: str) -> float:
    return observability.METRICS_SCRAPE_OPERATIONS_TOTAL.labels(
        status=status
    )._value.get()


def _duration_count(status: str) -> float:
    for metric in observability.METRICS_SCRAPE_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if sample.name.endswith("_count") and sample.labels.get("status") == status:
                return sample.value
    return 0.0


def test_metrics_scrape_records_ok_metric_and_debug_log(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.delenv("METRICS_AUTH_TOKEN", raising=False)
    before = _counter_value("ok")
    before_hist = _duration_count("ok")

    with caplog.at_level(logging.DEBUG, logger="app.routers.metrics"):
        res = client.get("/metrics")

    assert res.status_code == 200
    assert 'endpoint="/metrics"' not in res.text
    assert _counter_value("ok") == before + 1
    assert _duration_count("ok") == before_hist + 1
    assert any(
        "metrics_scrape_completed status=ok payload_bytes=" in r.message
        for r in caplog.records
    )


def test_metrics_scrape_unauthorized_records_metrics_without_leaking_token(
    monkeypatch, caplog
):
    secret = "TOP_SECRET_SCRAPE_TOKEN"
    bad_token = "WRONG_PROVIDED_TOKEN"
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setenv("METRICS_AUTH_TOKEN", secret)
    before = _counter_value("unauthorized")
    before_hist = _duration_count("unauthorized")

    with caplog.at_level(logging.WARNING, logger="app.routers.metrics"):
        missing_res = client.get("/metrics")
        bad_res = client.get(
            "/metrics", headers={"Authorization": f"Bearer {bad_token}"}
        )

    assert missing_res.status_code == 401
    assert bad_res.status_code == 401
    assert _counter_value("unauthorized") == before + 2
    assert _duration_count("unauthorized") == before_hist + 2
    assert any(
        "metrics_scrape_rejected status=unauthorized reason=missing_bearer_token"
        in r.message
        for r in caplog.records
    )
    assert any(
        "metrics_scrape_rejected status=unauthorized reason=invalid_token" in r.message
        for r in caplog.records
    )
    assert secret not in caplog.text
    assert bad_token not in caplog.text


def test_metrics_scrape_error_records_metric_and_log_without_leaking_detail(
    monkeypatch, caplog
):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.delenv("METRICS_AUTH_TOKEN", raising=False)
    before = _counter_value("error")
    before_hist = _duration_count("error")
    exc = RuntimeError("SECRET_INTERNAL_PROM_DETAIL")

    with (
        caplog.at_level(logging.ERROR, logger="app.routers.metrics"),
        patch.object(metrics_router, "render_metrics", side_effect=exc),
    ):
        res = client.get("/metrics")

    assert res.status_code == 500
    assert _counter_value("error") == before + 1
    assert _duration_count("error") == before_hist + 1
    metrics_records = [r for r in caplog.records if r.name == "app.routers.metrics"]
    assert any(
        "metrics_scrape_failed status=error error_type=RuntimeError" in r.message
        for r in metrics_records
    )
    assert all("SECRET_INTERNAL_PROM_DETAIL" not in r.message for r in metrics_records)


def test_metrics_scrape_disabled_skips_metrics_and_logs_debug(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    ok_before = _counter_value("ok")
    disabled_before = _counter_value("disabled")
    disabled_hist_before = _duration_count("disabled")

    with caplog.at_level(logging.DEBUG, logger="app.routers.metrics"):
        res = client.get("/metrics")

    assert res.status_code == 404
    assert _counter_value("ok") == ok_before
    assert _counter_value("disabled") == disabled_before
    assert _duration_count("disabled") == disabled_hist_before
    assert any(
        "metrics_scrape_rejected status=disabled reason=metrics_disabled" in r.message
        for r in caplog.records
    )
