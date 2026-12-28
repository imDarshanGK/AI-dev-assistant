"""Tests for error tracking observability metrics and logging."""

from __future__ import annotations

import logging
import sys
import types

from app import observability
from app.main import app
from app.services.error_tracking import _clamp_sample_rate, init_error_tracking
from fastapi.testclient import TestClient

client = TestClient(app)


def _counter_value(counter, **labels) -> float:
    return counter.labels(**labels)._value.get()


def test_init_error_tracking_records_disabled_invalid_enabled_and_failed(
    monkeypatch, caplog
):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    # 1. disabled
    before_disabled = _counter_value(
        observability.ERROR_TRACKING_INIT_TOTAL, outcome="disabled"
    )
    monkeypatch.setattr("app.services.error_tracking.settings.sentry_dsn", None)
    assert init_error_tracking() is False
    assert (
        _counter_value(observability.ERROR_TRACKING_INIT_TOTAL, outcome="disabled")
        == before_disabled + 1
    )

    # 2. invalid_dsn
    before_invalid = _counter_value(
        observability.ERROR_TRACKING_INIT_TOTAL, outcome="invalid_dsn"
    )
    monkeypatch.setattr(
        "app.services.error_tracking.settings.sentry_dsn", "not-a-valid-dsn"
    )
    assert init_error_tracking() is False
    assert (
        _counter_value(observability.ERROR_TRACKING_INIT_TOTAL, outcome="invalid_dsn")
        == before_invalid + 1
    )

    # 3. enabled (without logging secret DSN)
    before_enabled = _counter_value(
        observability.ERROR_TRACKING_INIT_TOTAL, outcome="enabled"
    )
    fake_sentry = types.ModuleType("sentry_sdk")
    fake_sentry.init = lambda **_kwargs: None
    monkeypatch.setitem(sys.modules, "sentry_sdk", fake_sentry)
    secret_dsn = "https://supersecretkey@sentry.example.com/123"
    monkeypatch.setattr("app.services.error_tracking.settings.sentry_dsn", secret_dsn)
    monkeypatch.setattr(
        "app.services.error_tracking.settings.sentry_traces_sample_rate", 0.25
    )

    with caplog.at_level(logging.INFO, logger="ai_assistant.api"):
        assert init_error_tracking() is True

    assert (
        _counter_value(observability.ERROR_TRACKING_INIT_TOTAL, outcome="enabled")
        == before_enabled + 1
    )
    assert any("sentry_enabled" in rec.message for rec in caplog.records)
    assert all("supersecretkey" not in rec.message for rec in caplog.records)

    # 4. failed
    before_failed = _counter_value(
        observability.ERROR_TRACKING_INIT_TOTAL, outcome="failed"
    )

    def _boom(**_kwargs):
        raise RuntimeError("boom")

    fake_sentry.init = _boom
    assert init_error_tracking() is False
    assert (
        _counter_value(observability.ERROR_TRACKING_INIT_TOTAL, outcome="failed")
        == before_failed + 1
    )

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "qyverixai_error_tracking_init_total" in metrics_resp.text


def test_clamp_sample_rate_records_min_and_max_metrics(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_min = _counter_value(
        observability.ERROR_TRACKING_RATE_CLAMPS_TOTAL, bound="min"
    )
    before_max = _counter_value(
        observability.ERROR_TRACKING_RATE_CLAMPS_TOTAL, bound="max"
    )

    assert _clamp_sample_rate(-0.2) == 0.0
    assert _clamp_sample_rate(2.5) == 1.0

    assert (
        _counter_value(observability.ERROR_TRACKING_RATE_CLAMPS_TOTAL, bound="min")
        == before_min + 1
    )
    assert (
        _counter_value(observability.ERROR_TRACKING_RATE_CLAMPS_TOTAL, bound="max")
        == before_max + 1
    )


def test_error_tracking_respects_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    before = _counter_value(observability.ERROR_TRACKING_INIT_TOTAL, outcome="disabled")
    monkeypatch.setattr("app.services.error_tracking.settings.sentry_dsn", "")
    assert init_error_tracking() is False
    assert (
        _counter_value(observability.ERROR_TRACKING_INIT_TOTAL, outcome="disabled")
        == before
    )
