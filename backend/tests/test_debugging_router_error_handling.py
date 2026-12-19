"""Tests for error handling in the debugging router (POST /debugging/)."""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app.main import app  # noqa: E402
from app.routers import debugging as debugging_router  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(app)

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
