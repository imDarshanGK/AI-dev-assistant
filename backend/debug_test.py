"""Regression tests for the debugging router (POST /debugging/).

Covers the main success path plus edge cases most likely to regress:
- Input validation (missing/empty code, language hints)
- Severity counting (error/warning/info)
- Summary formatting
- Error handling (detect_language, run_bug_detection failures)
- Missing severity key handling
"""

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
    """Test 500 response when detect_language raises an exception."""
    with patch.object(
        debugging_router, "detect_language", side_effect=RuntimeError("boom")
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to run code debugging."}


def test_debugging_returns_500_when_run_bug_detection_raises():
    """Test 500 response when run_bug_detection raises an exception."""
    with patch.object(
        debugging_router, "run_bug_detection", side_effect=RuntimeError("boom")
    ):
        response = client.post("/debugging/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to run code debugging."}


def test_debugging_handles_issue_missing_severity_key():
    """Test that issues without severity key are not counted in any category."""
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

    assert response.status_code == 200
    body = response.json()
    assert body["clean"] is False
    assert body["error_count"] == 0
    assert body["warning_count"] == 0
    assert body["info_count"] == 0
    assert len(body["issues"]) == 1


def test_debugging_returns_clean_response_when_no_issues():
    """Test successful response when no issues are detected."""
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
    assert body["summary"] == "✅ No issues detected!"


def test_debugging_success_path_with_mixed_severities():
    """Test successful debugging analysis with error, warning, and info issues."""
    fake_issues = [
        {
            "type": "ZeroDivisionError",
            "line": 1,
            "description": "Division by zero.",
            "suggestion": "Guard divisor.",
            "severity": "error",
            "code_snippet": "x = 1 / 0",
        },
        {
            "type": "Bare Except",
            "line": 2,
            "description": "Bare except clause.",
            "suggestion": "Specify exception.",
            "severity": "warning",
            "code_snippet": "except:",
        },
        {
            "type": "Print Debugging",
            "line": 3,
            "description": "Print statement found.",
            "suggestion": "Use logging.",
            "severity": "info",
            "code_snippet": "print('debug')",
        },
    ]
    with (
        patch.object(debugging_router, "detect_language", return_value="Python") as mock_detect,
        patch.object(debugging_router, "run_bug_detection", return_value=fake_issues) as mock_run,
    ):
        response = client.post(
            "/debugging/",
            json={"code": "x = 1 / 0\nexcept:\nprint('debug')\n", "language": "py"},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["clean"] is False
    assert body["error_count"] == 1
    assert body["warning_count"] == 1
    assert body["info_count"] == 1
    assert len(body["issues"]) == 3
    assert "Found 3 issue(s): 1 error(s), 1 warning(s), 1 info." in body["summary"]
    # Code is stripped by validator, so trailing newline is removed
    mock_detect.assert_called_once_with("x = 1 / 0\nexcept:\nprint('debug')", "py")
    mock_run.assert_called_once_with("x = 1 / 0\nexcept:\nprint('debug')", "Python")


def test_debugging_rejects_missing_or_empty_code():
    """Test input validation for missing or empty code payloads."""
    res_missing = client.post("/debugging/", json={})
    assert res_missing.status_code == 422

    res_empty = client.post("/debugging/", json={"code": "   "})
    assert res_empty.status_code == 422


def test_debugging_rejects_code_exceeding_limit():
    """Test that code exceeding 50,000 characters is rejected."""
    huge_code = "x = 1\n" * 20000  # 60,000+ characters
    response = client.post("/debugging/", json={"code": huge_code})
    assert response.status_code == 422


def test_debugging_passes_language_hint_to_detect_language():
    """Test that language hint is passed to detect_language function."""
    with (
        patch.object(debugging_router, "detect_language", return_value="JavaScript") as mock_detect,
        patch.object(debugging_router, "run_bug_detection", return_value=[]),
    ):
        response = client.post("/debugging/", json={"code": "console.log('hi')", "language": "js"})

    assert response.status_code == 200
    mock_detect.assert_called_once_with("console.log('hi')", "js")


def test_debugging_counts_only_error_severity():
    """Test that only 'error' severity issues are counted as errors."""
    fake_issues = [
        {"type": "Error1", "line": 1, "description": "d1", "suggestion": "s1", "severity": "error"},
        {"type": "Error2", "line": 2, "description": "d2", "suggestion": "s2", "severity": "error"},
        {"type": "Warning1", "line": 3, "description": "d3", "suggestion": "s3", "severity": "warning"},
    ]
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=fake_issues),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 200
    body = response.json()
    assert body["error_count"] == 2
    assert body["warning_count"] == 1
    assert body["info_count"] == 0


def test_debugging_counts_only_warning_severity():
    """Test that only 'warning' severity issues are counted as warnings."""
    fake_issues = [
        {"type": "Warning1", "line": 1, "description": "d1", "suggestion": "s1", "severity": "warning"},
        {"type": "Warning2", "line": 2, "description": "d2", "suggestion": "s2", "severity": "warning"},
    ]
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=fake_issues),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 200
    body = response.json()
    assert body["error_count"] == 0
    assert body["warning_count"] == 2
    assert body["info_count"] == 0


def test_debugging_counts_only_info_severity():
    """Test that only 'info' severity issues are counted as info."""
    fake_issues = [
        {"type": "Info1", "line": 1, "description": "d1", "suggestion": "s1", "severity": "info"},
        {"type": "Info2", "line": 2, "description": "d2", "suggestion": "s2", "severity": "info"},
    ]
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=fake_issues),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 200
    body = response.json()
    assert body["error_count"] == 0
    assert body["warning_count"] == 0
    assert body["info_count"] == 2


def test_debugging_summary_format_with_zero_issues():
    """Test summary format when no issues are found."""
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[]),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == "✅ No issues detected!"


def test_debugging_summary_format_with_issues():
    """Test summary format when issues are found."""
    fake_issues = [
        {"type": "Error1", "line": 1, "description": "d1", "suggestion": "s1", "severity": "error"},
        {"type": "Warning1", "line": 2, "description": "d2", "suggestion": "s2", "severity": "warning"},
        {"type": "Info1", "line": 3, "description": "d3", "suggestion": "s3", "severity": "info"},
    ]
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=fake_issues),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 200
    body = response.json()
    assert "Found 3 issue(s): 1 error(s), 1 warning(s), 1 info." in body["summary"]


def test_debugging_echoes_code_in_response():
    """Test that the original code is echoed back in the response (stripped)."""
    code = "def hello():\n    print('world')\n"
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[]),
    ):
        response = client.post("/debugging/", json={"code": code})

    assert response.status_code == 200
    body = response.json()
    # Code is stripped by validator
    assert body["code"] == "def hello():\n    print('world')"


def test_debugging_returns_issues_list():
    """Test that issues are returned in the response."""
    fake_issues = [
        {
            "type": "ZeroDivisionError",
            "line": 1,
            "description": "Division by zero.",
            "suggestion": "Guard divisor.",
            "severity": "error",
            "code_snippet": "x = 1 / 0",
        },
    ]
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=fake_issues),
    ):
        response = client.post("/debugging/", json={"code": "x = 1 / 0\n"})

    assert response.status_code == 200
    body = response.json()
    assert body["issues"] == fake_issues
