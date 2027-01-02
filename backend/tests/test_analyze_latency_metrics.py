"""Tests for request latency histograms across core analysis endpoints."""

from __future__ import annotations

import io
import os
import sys
import uuid
import zipfile

import pytest
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402

client = TestClient(app)


def _sample_count(endpoint: str, cache_status: str, outcome: str) -> float:
    """Return the current Prometheus histogram sample count for the label tuple."""
    value = REGISTRY.get_sample_value(
        "qyverixai_analyze_request_duration_seconds_count",
        labels={
            "endpoint": endpoint,
            "cache_status": cache_status,
            "outcome": outcome,
        },
    )
    return float(value or 0.0)


def _build_zip_bytes(filename: str, source: str) -> bytes:
    """Create an in-memory ZIP archive holding a single source file."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(filename, source)
    return buffer.getvalue()


def test_analyze_endpoint_records_cache_miss_and_hit_histogram(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    unique_token = uuid.uuid4().hex
    payload = {
        "code": f"def compute_{unique_token}(x):\n    return x + 1\n",
        "language": "python",
    }

    miss_before = _sample_count("/analyze/", "miss", "success")
    hit_before = _sample_count("/analyze/", "hit", "success")

    first = client.post("/analyze/", json=payload)
    assert first.status_code == 200
    assert first.headers.get("X-Cache") == "MISS"

    second = client.post("/analyze/", json=payload)
    assert second.status_code == 200
    assert second.headers.get("X-Cache") == "HIT"

    assert _sample_count("/analyze/", "miss", "success") == miss_before + 1.0
    assert _sample_count("/analyze/", "hit", "success") == hit_before + 1.0

    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    body = metrics_resp.text
    assert "# TYPE qyverixai_analyze_request_duration_seconds histogram" in body
    assert "qyverixai_analyze_request_duration_seconds_bucket" in body
    assert 'endpoint="/analyze/"' in body


def test_stream_zip_and_single_stage_endpoints_record_latency(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    code = "def greet(name):\n    return f'hello {name}'\n"

    stream_before = _sample_count("/analyze/stream", "bypass", "success")
    post_stream = client.post(
        "/analyze/stream", json={"code": code, "language": "python"}
    )
    assert post_stream.status_code == 200
    assert '"type": "done"' in post_stream.text

    get_stream = client.get(
        "/analyze/stream", params={"code": code, "language": "python"}
    )
    assert get_stream.status_code == 200
    assert '"type": "done"' in get_stream.text
    assert _sample_count("/analyze/stream", "bypass", "success") == stream_before + 2.0

    zip_ok_before = _sample_count("/analyze/zip/", "bypass", "success")
    zip_err_before = _sample_count("/analyze/zip/", "bypass", "error")

    zip_bytes = _build_zip_bytes("sample.py", code)
    zip_resp = client.post(
        "/analyze/zip/",
        files={"file": ("sample.zip", zip_bytes, "application/zip")},
    )
    assert zip_resp.status_code == 200

    bad_zip_resp = client.post(
        "/analyze/zip/",
        files={"file": ("notes.txt", b"not a zip", "text/plain")},
    )
    assert bad_zip_resp.status_code == 400

    assert _sample_count("/analyze/zip/", "bypass", "success") == zip_ok_before + 1.0
    assert _sample_count("/analyze/zip/", "bypass", "error") == zip_err_before + 1.0

    for path in ("/explanation/", "/debugging/"):
        before = _sample_count(path, "bypass", "success")
        resp = client.post(path, json={"code": code, "language": "python"})
        assert resp.status_code == 200
        assert _sample_count(path, "bypass", "success") == before + 1.0


def test_analyze_latency_histogram_respects_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")

    before = _sample_count("/explanation/", "bypass", "success")
    resp = client.post(
        "/explanation/",
        json={"code": "def noop():\n    pass\n", "language": "python"},
    )
    assert resp.status_code == 200
    assert _sample_count("/explanation/", "bypass", "success") == before
    assert client.get("/metrics").status_code == 404


@pytest.mark.parametrize(
    "code, status, outcome",
    [
        ("print(1)", 200, "success"),
        ("\x00", 422, "error"),  # Empty after sanitization.
    ],
)
def test_suggestions_records_one_latency_outcome(monkeypatch, code, status, outcome):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    path = "/suggestions/"
    before = {
        label: _sample_count(path, "bypass", label) for label in ("success", "error")
    }

    response = client.post(path, json={"code": code, "language": "python"})

    assert response.status_code == status
    for label, count in before.items():
        assert _sample_count(path, "bypass", label) == count + (label == outcome)
