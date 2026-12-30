"""Error-handling tests for the analyze router (/analyze/, /analyze/stream, /analyze/zip/)."""

from __future__ import annotations

import io
import json
import logging
import os
import sys
import zipfile
from unittest.mock import PropertyMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app import main as app_main  # noqa: E402
from app.routers import analyze as analyze_router  # noqa: E402
from app.services.cache import cache  # noqa: E402

client = TestClient(app_main.app)

SAMPLE_PYTHON = "def ok():\n    return 1\n"


def _build_zip(entries: dict[str, str | bytes]) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    buf.seek(0)
    return buf


@pytest.fixture(autouse=True)
def _reset_state():
    app_main._request_counts.clear()
    cache.clear_memory()
    with (
        patch.object(
            type(analyze_router.llm_analysis_client),
            "enabled",
            new_callable=PropertyMock,
            return_value=False,
        ),
        patch("app.services.cache.settings.cache_enabled", True),
        patch("app.services.cache.settings.cache_ttl_seconds", 300),
    ):
        yield
    cache.clear_memory()
    app_main._request_counts.clear()


def test_analyze_returns_504_on_timeout(caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.analyze"),
        patch.object(
            analyze_router,
            "hybrid_analysis",
            side_effect=TimeoutError("INTERNAL_ANALYZE_TIMEOUT"),
        ),
    ):
        response = client.post("/analyze/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 504
    assert response.json() == {"detail": "Code analysis timed out."}
    assert "INTERNAL_ANALYZE_TIMEOUT" not in response.text
    assert any(
        "analyze_timed_out operation=analyze" in r.message for r in caplog.records
    )


def test_analyze_returns_422_on_value_error(caplog):
    with (
        caplog.at_level(logging.WARNING, logger="app.routers.analyze"),
        patch.object(
            analyze_router,
            "hybrid_analysis",
            side_effect=ValueError(""),
        ),
    ):
        response = client.post("/analyze/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid analysis input."}
    assert any(
        "analyze_invalid_input operation=analyze" in r.message for r in caplog.records
    )


def test_analyze_returns_500_without_leaking_and_preserves_http_exception():
    with patch.object(
        analyze_router,
        "hybrid_analysis",
        side_effect=RuntimeError("SECRET_ANALYZE_DSN"),
    ):
        err_res = client.post("/analyze/", json={"code": SAMPLE_PYTHON})

    assert err_res.status_code == 500
    assert err_res.json() == {"detail": "Failed to analyze code."}
    assert "SECRET_ANALYZE_DSN" not in err_res.text

    with patch.object(
        analyze_router,
        "hybrid_analysis",
        side_effect=HTTPException(status_code=503, detail="Analyzer unavailable"),
    ):
        http_res = client.post("/analyze/", json={"code": SAMPLE_PYTHON})

    assert http_res.status_code == 503
    assert http_res.json() == {"detail": "Analyzer unavailable"}


@pytest.mark.parametrize("bad_payload", [None, "bad", {"suggestions": "bad"}])
def test_analyze_returns_500_on_invalid_payload_shape(bad_payload):
    with patch.object(analyze_router, "hybrid_analysis", return_value=bad_payload):
        res = client.post("/analyze/", json={"code": SAMPLE_PYTHON})

    assert res.status_code == 500
    assert res.json() == {"detail": "Failed to analyze code."}


def test_analyze_degrades_gracefully_on_cache_and_vuln_correlation_errors(caplog):
    fake_payload = {
        "provider": "rule-based",
        "model": "qyverix-engine-v3",
        "explanation": {
            "language": "Python",
            "summary": "Simple function.",
            "key_points": [],
            "complexity": "Beginner",
            "line_count": 2,
            "function_count": 1,
            "class_count": 0,
            "cyclomatic_complexity": 1,
            "complexity_risk": "Low",
        },
        "debugging": {
            "issues": [],
            "summary": "✅ No issues detected!",
            "clean": True,
            "error_count": 0,
            "warning_count": 0,
            "info_count": 0,
            "code": SAMPLE_PYTHON,
        },
        "suggestions": {
            "suggestions": [],
            "overall_score": 90,
            "grade": "A",
            "next_step": "Keep up the clean code.",
            "dependencies": ["requests"],
        },
        "analysis_time_ms": 1.0,
        "mode": "rule-based",
        "optimized_version": None,
    }

    with (
        caplog.at_level(logging.WARNING, logger="app.routers.analyze"),
        patch.object(cache, "get", side_effect=RuntimeError("REDIS_DOWN")),
        patch.object(cache, "set", side_effect=RuntimeError("REDIS_WRITE_ERR")),
        patch.object(analyze_router, "hybrid_analysis", return_value=fake_payload),
        patch.object(
            analyze_router,
            "correlate_vulnerabilities",
            side_effect=RuntimeError("NVD_OFFLINE"),
        ),
    ):
        res = client.post("/analyze/", json={"code": SAMPLE_PYTHON})

    assert res.status_code == 200
    assert res.json()["vulnerabilities"] == []
    assert any("analyze_cache_failed" in r.message for r in caplog.records)
    assert any(
        "analyze_vuln_correlation_failed operation=analyze" in r.message
        for r in caplog.records
    )


def test_analyze_stream_emits_safe_error_event_on_failure(caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.analyze"),
        patch.object(
            analyze_router,
            "run_explanation",
            side_effect=RuntimeError("SECRET_STREAM_TRACE"),
        ),
    ):
        res = client.post("/analyze/stream", json={"code": SAMPLE_PYTHON})

    assert res.status_code == 200
    events = [
        json.loads(line.removeprefix("data: "))
        for line in res.text.splitlines()
        if line.startswith("data: ")
    ]
    assert events[-1] == {"type": "error", "detail": "Failed to stream code analysis."}
    assert "SECRET_STREAM_TRACE" not in res.text
    assert any("analyze_stream_failed" in r.message for r in caplog.records)


def test_analyze_zip_rejects_invalid_content_length_and_read_error():
    bad_hdr = client.post(
        "/analyze/zip/",
        files={
            "file": ("project.zip", _build_zip({"a.py": "x = 1"}), "application/zip")
        },
        headers={"Content-Length": "not-a-number"},
    )
    assert bad_hdr.status_code == 400
    assert bad_hdr.json() == {"detail": "Invalid Content-Length header"}

    async def _broken_read(self, _size: int = -1):
        raise OSError("DISK_STREAM_ERR")

    with patch.object(UploadFile, "read", _broken_read):
        read_err = client.post(
            "/analyze/zip/",
            files={
                "file": (
                    "project.zip",
                    _build_zip({"a.py": "x = 1"}),
                    "application/zip",
                )
            },
        )

    assert read_err.status_code == 400
    assert read_err.json() == {"detail": "Failed to read uploaded ZIP file."}
    assert "DISK_STREAM_ERR" not in read_err.text


def test_analyze_zip_maps_full_analysis_failure_safely():
    with patch.object(
        analyze_router,
        "full_analysis",
        side_effect=RuntimeError("INTERNAL_ZIP_WORKER_ERR"),
    ):
        res = client.post(
            "/analyze/zip/",
            files={
                "file": (
                    "project.zip",
                    _build_zip({"a.py": "x = 1"}),
                    "application/zip",
                )
            },
        )

    assert res.status_code == 500
    assert res.json() == {"detail": "Failed to analyze ZIP archive."}
    assert "INTERNAL_ZIP_WORKER_ERR" not in res.text
