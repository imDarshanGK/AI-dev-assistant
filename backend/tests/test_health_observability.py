"""Observability tests for health router metrics and structured logging."""

from __future__ import annotations

import logging
import os
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import observability  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import health as health_router  # noqa: E402

client = TestClient(app)


def _counter_value(probe: str, status: str) -> float:
    return observability.HEALTH_CHECK_OPERATIONS_TOTAL.labels(
        probe=probe, status=status
    )._value.get()


def _duration_count(probe: str) -> float:
    for metric in observability.HEALTH_CHECK_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if sample.name.endswith("_count") and sample.labels.get("probe") == probe:
                return sample.value
    return 0.0


def test_liveness_probe_records_metrics_and_debug_log(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = _counter_value("live", "ok")
    before_hist = _duration_count("live")

    with caplog.at_level(logging.DEBUG, logger="app.routers.health"):
        res = client.get("/healthz/live")

    assert res.status_code == 200
    assert _counter_value("live", "ok") == before + 1
    assert _duration_count("live") == before_hist + 1
    assert any(
        "health_probe_completed probe=live status=ok" in r.message
        for r in caplog.records
    )


def test_readiness_probe_records_ok_and_degraded_without_leaking_dsn(
    monkeypatch, caplog
):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    ok_before = _counter_value("ready", "ok")
    deg_before = _counter_value("ready", "degraded")

    with caplog.at_level(logging.DEBUG, logger="app.routers.health"):
        ok_res = client.get("/healthz/ready")
    assert ok_res.status_code == 200
    assert _counter_value("ready", "ok") == ok_before + 1

    raw_exc = RuntimeError(
        "postgresql://user:SECRET_DB_PASS@db.internal:5432/app\ndetail line"
    )
    caplog.clear()
    with (
        caplog.at_level(logging.WARNING, logger="app.routers.health"),
        patch.object(health_router.engine, "connect", side_effect=raw_exc),
    ):
        deg_res = client.get("/healthz/ready")

    assert deg_res.status_code == 503
    assert _counter_value("ready", "degraded") == deg_before + 1
    assert any(
        "health_probe_degraded probe=ready dependency=database error_type=RuntimeError"
        in r.message
        for r in caplog.records
    )
    assert "SECRET_DB_PASS" not in caplog.text


def test_log_levels_probe_records_metrics(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = _counter_value("log_levels", "ok")

    with caplog.at_level(logging.DEBUG, logger="app.routers.health"):
        res = client.get("/healthz/log-levels")

    assert res.status_code == 200
    assert _counter_value("log_levels", "ok") == before + 1
    assert any(
        "health_probe_completed probe=log_levels status=ok" in r.message
        for r in caplog.records
    )


def test_health_metrics_respect_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    before = _counter_value("live", "ok")
    before_hist = _duration_count("live")

    res = client.get("/healthz/live")

    assert res.status_code == 200
    assert _counter_value("live", "ok") == before
    assert _duration_count("live") == before_hist


def test_readiness_degraded_log_names_the_history_db_when_it_fails(caplog):
    def _broken_history_check():
        return False, "OperationalError: unable to open database file", 0.1

    with (
        caplog.at_level(logging.WARNING, logger="app.routers.health"),
        patch.object(health_router, "_check_history_db", _broken_history_check),
    ):
        res = client.get("/healthz/ready")

    assert res.status_code == 503
    assert any(
        "health_probe_degraded probe=ready dependency=history_db error_type=OperationalError"
        in r.message
        for r in caplog.records
    )
