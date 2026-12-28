"""Tests for upload file router observability metrics."""

from __future__ import annotations

import os
import sys
from io import BytesIO

from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402

client = TestClient(app)


def _validation_count(outcome: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_upload_file_validations_total",
            {"outcome": outcome},
        )
        or 0.0
    )


def _duration_count(outcome: str) -> float:
    return (
        REGISTRY.get_sample_value(
            "qyverixai_upload_file_validation_duration_seconds_count",
            {"outcome": outcome},
        )
        or 0.0
    )


def _size_count() -> float:
    return REGISTRY.get_sample_value("qyverixai_upload_file_size_bytes_count") or 0.0


def test_upload_file_validation_success_records_metrics(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_total = _validation_count("success")
    before_dur = _duration_count("success")
    before_size = _size_count()

    response = client.post(
        "/upload/validate",
        files={"file": ("sample.py", BytesIO(b"print('hello')"), "text/x-python")},
    )
    assert response.status_code == 200

    assert _validation_count("success") == before_total + 1
    assert _duration_count("success") == before_dur + 1
    assert _size_count() == before_size + 1

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    body = metrics_resp.text
    assert "qyverixai_upload_file_validations_total" in body
    assert "qyverixai_upload_file_validation_duration_seconds" in body
    assert "qyverixai_upload_file_size_bytes" in body
    assert 'outcome="success"' in body


def test_upload_file_validation_invalid_file_records_metric(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_total = _validation_count("invalid_file")
    before_dur = _duration_count("invalid_file")
    before_size = _size_count()

    response = client.post(
        "/upload/validate",
        files={"file": ("virus.exe", BytesIO(b"malware"), "application/octet-stream")},
    )
    assert response.status_code == 415

    assert _validation_count("invalid_file") == before_total + 1
    assert _duration_count("invalid_file") == before_dur + 1
    assert _size_count() == before_size + 1


def test_upload_file_validation_oversized_records_metric(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_total = _validation_count("oversized")
    before_dur = _duration_count("oversized")
    before_size = _size_count()

    response = client.post(
        "/upload/validate",
        files={"file": ("big.txt", BytesIO(b"a" * (6 * 1024 * 1024)), "text/plain")},
    )
    assert response.status_code == 413

    assert _validation_count("oversized") == before_total + 1
    assert _duration_count("oversized") == before_dur + 1
    assert _size_count() == before_size + 1


def test_upload_file_observability_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")

    before_success = _validation_count("success")
    before_invalid = _validation_count("invalid_file")
    before_dur = _duration_count("success")
    before_size = _size_count()

    ok_resp = client.post(
        "/upload/validate",
        files={"file": ("sample.txt", BytesIO(b"hello"), "text/plain")},
    )
    assert ok_resp.status_code == 200

    bad_resp = client.post(
        "/upload/validate",
        files={"file": ("bad.exe", BytesIO(b"bad"), "application/octet-stream")},
    )
    assert bad_resp.status_code == 415

    assert _validation_count("success") == before_success
    assert _validation_count("invalid_file") == before_invalid
    assert _duration_count("success") == before_dur
    assert _size_count() == before_size

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 404
