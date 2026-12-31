"""Tests for file validator service observability metrics and safe logging."""

from __future__ import annotations

import logging
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import main as app_main  # noqa: E402
from app.observability import (  # noqa: E402
    FILE_VALIDATOR_OPERATION_DURATION_SECONDS,
    FILE_VALIDATOR_OPERATIONS_TOTAL,
)
from app.utils import file_validator  # noqa: E402

client = TestClient(app_main.app, raise_server_exceptions=False)


def _counter_value(operation: str, outcome: str) -> float:
    return FILE_VALIDATOR_OPERATIONS_TOTAL.labels(
        operation=operation, outcome=outcome
    )._value.get()


def _duration_count(operation: str) -> float:
    for metric in FILE_VALIDATOR_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name
                == "qyverixai_file_validator_operation_duration_seconds_count"
                and sample.labels.get("operation") == operation
            ):
                return sample.value
    return 0.0


def test_file_validator_success_records_metrics_and_safe_logs(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_validate = _counter_value("validate_file", "success")
    before_detect = _counter_value("detect_mime_type", "success")
    before_duration = _duration_count("validate_file")

    secret_bytes = b"SECRET_FILE_BODY = 123\n"
    with caplog.at_level(logging.DEBUG, logger="app.utils.file_validator"):
        detected = file_validator.validate_file("secret_sample.py", secret_bytes)

    assert detected in {"text/x-python", "text/plain"}
    assert _counter_value("validate_file", "success") == before_validate + 1
    assert _counter_value("detect_mime_type", "success") == before_detect + 1
    assert _duration_count("validate_file") == before_duration + 1

    logs = [rec for rec in caplog.records if rec.name == "app.utils.file_validator"]
    assert any(
        "file_validator_completed operation=validate_file duration_ms=" in r.message
        for r in logs
    )
    assert all("SECRET_FILE_BODY" not in r.message for r in logs)
    assert all("secret_sample.py" not in r.message for r in logs)

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    assert "qyverixai_file_validator_operations_total" in metrics_res.text
    assert "qyverixai_file_validator_operation_duration_seconds" in metrics_res.text


def test_file_validator_rejection_and_error_outcomes(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_rejected = _counter_value("validate_file", "rejected")
    before_error = _counter_value("detect_mime_type", "error")
    before_validate_error = _counter_value("validate_file", "error")

    with caplog.at_level(logging.WARNING, logger="app.utils.file_validator"):
        with pytest.raises(ValueError):
            file_validator.validate_file("blocked_secret.exe", b"MZ")

    assert _counter_value("validate_file", "rejected") == before_rejected + 1
    assert any(
        "file_validator_rejected operation=validate_file duration_ms=" in r.message
        for r in caplog.records
    )

    def _broken_magic(*_args, **_kwargs):
        raise file_validator.magic.MagicException("SECRET_MAGIC_PATH /etc/magic")

    monkeypatch.setattr(file_validator.magic, "Magic", _broken_magic)

    with caplog.at_level(logging.ERROR, logger="app.utils.file_validator"):
        with pytest.raises(file_validator.magic.MagicException):
            file_validator.validate_file("ok.py", b"print(1)")

    assert _counter_value("detect_mime_type", "error") == before_error + 1
    assert _counter_value("validate_file", "error") == before_validate_error + 1
    assert any(
        "file_validator_failed operation=detect_mime_type error_type=MagicException"
        in r.message
        for r in caplog.records
    )
    assert "SECRET_MAGIC_PATH" not in caplog.text


def test_file_validator_metrics_disabled_skips_prometheus(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")

    before = _counter_value("validate_file", "success")
    before_duration = _duration_count("validate_file")

    file_validator.validate_file("ok.txt", b"hello world\n")

    assert _counter_value("validate_file", "success") == before
    assert _duration_count("validate_file") == before_duration
    assert client.get("/metrics").status_code == 404
