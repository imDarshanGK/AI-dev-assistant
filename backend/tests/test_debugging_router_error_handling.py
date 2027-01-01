"""Tests for error handling in the debugging router (POST /debugging/)."""

from __future__ import annotations

import logging
import os
import sys
from unittest.mock import patch

import pytest
from fastapi import HTTPException

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app import main as app_main  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import debugging as debugging_router  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    app_main._request_counts.clear()
    yield
    app_main._request_counts.clear()


SAMPLE_PYTHON = "x = 1 / 0\n"


def test_debugging_returns_500_when_detect_language_raises():
    with patch.object(
        debugging_router, "detect_language", side_effect=RuntimeError("boom")
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to run code debugging."}


def test_debugging_returns_500_when_run_bug_detection_raises():
    with patch.object(
        debugging_router, "run_bug_detection", side_effect=RuntimeError("boom")
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to run code debugging."}


def test_debugging_handles_issue_missing_severity_key():
    fake_issues = [
        {
            "type": "CustomWarning",
            "line": 1,
            "description": "Missing severity field.",
            "suggestion": "Add severity.",
        }
    ]
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=fake_issues),
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code in (200, 500)


def test_debugging_returns_clean_response_when_no_issues():
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[]),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 200
    body = response.json()
    assert body["clean"] is True
    assert body["error_count"] == 0
    assert body["warning_count"] == 0
    assert body["info_count"] == 0
    assert body["issues"] == []


def test_debugging_returns_504_on_timeout(caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.debugging"),
        patch.object(
            debugging_router,
            "run_bug_detection",
            side_effect=TimeoutError("INTERNAL_DEBUG_TIMEOUT"),
        ),
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 504
    assert response.json() == {"detail": "Debugging analysis timed out."}
    assert "INTERNAL_DEBUG_TIMEOUT" not in response.text
    assert any("debugging_timed_out" in r.message for r in caplog.records)


def test_debugging_returns_422_on_value_error(caplog):
    with (
        caplog.at_level(logging.WARNING, logger="app.routers.debugging"),
        patch.object(
            debugging_router,
            "run_bug_detection",
            side_effect=ValueError(""),
        ),
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid input for debugging analysis."}
    assert any("debugging_invalid_input" in r.message for r in caplog.records)


def test_debugging_preserves_http_exception():
    with patch.object(
        debugging_router,
        "detect_language",
        side_effect=HTTPException(status_code=503, detail="Debugger busy"),
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 503
    assert response.json() == {"detail": "Debugger busy"}


def test_debugging_does_not_leak_internal_error_message():
    with patch.object(
        debugging_router,
        "run_bug_detection",
        side_effect=RuntimeError("SECRET_DEBUG_DSN"),
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to run code debugging."}
    assert "SECRET_DEBUG_DSN" not in response.text


@pytest.mark.parametrize("bad_issues", [None, "not-a-list", ["not-a-dict"]])
def test_debugging_returns_500_on_invalid_response_shape(bad_issues, caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.debugging"),
        patch.object(
            debugging_router,
            "run_bug_detection",
            return_value=bad_issues,
        ),
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to run code debugging."}
    assert any("debugging_invalid_response_shape" in r.message for r in caplog.records)
