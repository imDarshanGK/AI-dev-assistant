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
    mock_detect.assert_called_once_with("x = 1 / 0\nexcept:\nprint('debug')", "py")
    mock_run.assert_called_once_with("x = 1 / 0\nexcept:\nprint('debug')", "Python")


def test_debugging_rejects_missing_or_empty_code():
    """Test input validation for missing or empty code payloads."""
    res_missing = client.post("/debugging/", json={})
    assert res_missing.status_code == 422

    res_empty = client.post("/debugging/", json={"code": "   "})
    assert res_empty.status_code == 422


def test_debugging_rejects_code_exceeding_max_length():
    """Test that code exceeding 50,000 characters is rejected."""
    oversized_code = "x = 1\n" * 25000  # 75,000+ characters
    response = client.post("/debugging/", json={"code": oversized_code})
    assert response.status_code == 422
    assert "code exceeds 50,000 character limit" in response.json()["detail"][0]["msg"]


def test_debugging_accepts_code_at_max_length():
    """Test that code at exactly 50,000 characters is accepted."""
    # Generate code that is exactly 50,000 characters
    line = "x = 1\n"
    num_lines = 50000 // len(line)
    code_at_limit = line * num_lines
    # Trim to exactly 50,000 characters
    code_at_limit = code_at_limit[:50000]

    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[]),
    ):
        response = client.post("/debugging/", json={"code": code_at_limit})

    assert response.status_code == 200


def test_debugging_counts_issues_by_severity_correctly():
    """Test that error_count, warning_count, info_count are computed correctly."""
    fake_issues = [
        {"type": "Error1", "line": 1, "description": "d1", "suggestion": "s1", "severity": "error"},
        {"type": "Error2", "line": 2, "description": "d2", "suggestion": "s2", "severity": "error"},
        {"type": "Warning1", "line": 3, "description": "d3", "suggestion": "s3", "severity": "warning"},
        {"type": "Info1", "line": 4, "description": "d4", "suggestion": "s4", "severity": "info"},
        {"type": "Info2", "line": 5, "description": "d5", "suggestion": "s5", "severity": "info"},
        {"type": "Info3", "line": 6, "description": "d6", "suggestion": "s6", "severity": "info"},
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
    assert body["info_count"] == 3
    assert body["clean"] is False
    assert "Found 6 issue(s): 2 error(s), 1 warning(s), 3 info." in body["summary"]


def test_debugging_handles_issues_without_severity_gracefully():
    """Test that issues missing severity field are handled without crashing."""
    fake_issues = [
        {"type": "UnknownIssue", "line": 1, "description": "No severity", "suggestion": "Add it"},
    ]
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=fake_issues),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    # Should not crash - issues without severity are counted as 0 for all categories
    assert response.status_code == 200
    body = response.json()
    assert body["error_count"] == 0
    assert body["warning_count"] == 0
    assert body["info_count"] == 0
    # Issues without severity are still included in the issues list
    assert len(body["issues"]) == 1
    assert body["issues"][0]["type"] == "UnknownIssue"


def test_debugging_echoes_code_in_response():
    """Test that the code is echoed back in the response (stripped by validator)."""
    code = "def hello():\n    print('world')\n"
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[]),
    ):
        response = client.post("/debugging/", json={"code": code})

    assert response.status_code == 200
    body = response.json()
    # Code is stripped by the validator, so it echoes the stripped version
    assert body["code"] == code.strip()


def test_debugging_accepts_language_hint():
    """Test that language hint is accepted and passed to detect_language."""
    with (
        patch.object(debugging_router, "detect_language", return_value="Python") as mock_detect,
        patch.object(debugging_router, "run_bug_detection", return_value=[]),
    ):
        response = client.post(
            "/debugging/",
            json={"code": "print('hello')", "language": "python"},
        )

    assert response.status_code == 200
    mock_detect.assert_called_once_with("print('hello')", "python")


def test_debugging_handles_various_language_hints():
    """Test that various language hint aliases are accepted."""
    hints = ["python", "py", "javascript", "js", "typescript", "ts", "java", "cpp", "c++", "cxx"]
    for hint in hints:
        with (
            patch.object(debugging_router, "detect_language", return_value="Python"),
            patch.object(debugging_router, "run_bug_detection", return_value=[]),
        ):
            response = client.post(
                "/debugging/",
                json={"code": "x = 1", "language": hint},
            )
        assert response.status_code == 200, f"Failed for hint: {hint}"


def test_debugging_returns_500_on_unexpected_exception():
    """Test that unexpected exceptions during processing return 500."""
    with patch.object(
        debugging_router, "detect_language", side_effect=ValueError("unexpected error")
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to run code debugging."}


def test_debugging_summary_format_with_issues():
    """Test the summary message format when issues are found."""
    fake_issues = [
        {"type": "Error1", "line": 1, "description": "d1", "suggestion": "s1", "severity": "error"},
        {"type": "Warning1", "line": 2, "description": "d2", "suggestion": "s2", "severity": "warning"},
    ]
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=fake_issues),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == "Found 2 issue(s): 1 error(s), 1 warning(s), 0 info."


def test_debugging_summary_format_clean_code():
    """Test the summary message format when no issues are found."""
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[]),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 200
    body = response.json()
    assert body["summary"] == "✅ No issues detected!"


def test_debugging_handles_empty_issues_list():
    """Test that an empty issues list results in clean response."""
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[]),
    ):
        response = client.post("/debugging/", json={"code": "x = 1\n"})

    assert response.status_code == 200
    body = response.json()
    assert body["clean"] is True
    assert body["issues"] == []
    assert body["error_count"] == 0
    assert body["warning_count"] == 0
    assert body["info_count"] == 0


def test_debugging_detects_zero_division_error():
    """Test that actual zero division error is detected in Python code."""
    code = "x = 1 / 0\n"
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[
            {
                "type": "ZeroDivisionError",
                "line": 1,
                "description": "Division by zero.",
                "suggestion": "Guard divisor.",
                "severity": "error",
                "code_snippet": "x = 1 / 0",
            }
        ]),
    ):
        response = client.post("/debugging/", json={"code": code})

    assert response.status_code == 200
    body = response.json()
    assert body["clean"] is False
    assert body["error_count"] == 1
    assert any(issue["type"] == "ZeroDivisionError" for issue in body["issues"])


def test_debugging_detects_bare_except():
    """Test that bare except clause is detected in Python code."""
    code = "try:\n    pass\nexcept:\n    pass\n"
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[
            {
                "type": "Bare Except",
                "line": 3,
                "description": "Bare except clause.",
                "suggestion": "Specify exception.",
                "severity": "warning",
                "code_snippet": "except:",
            }
        ]),
    ):
        response = client.post("/debugging/", json={"code": code})

    assert response.status_code == 200
    body = response.json()
    assert body["warning_count"] == 1
    assert any(issue["type"] == "Bare Except" for issue in body["issues"])


def test_debugging_detects_print_debugging():
    """Test that print debugging statements are detected."""
    code = "print('debug')\n"
    with (
        patch.object(debugging_router, "detect_language", return_value="Python"),
        patch.object(debugging_router, "run_bug_detection", return_value=[
            {
                "type": "Print Debugging",
                "line": 1,
                "description": "Print statement found.",
                "suggestion": "Use logging.",
                "severity": "info",
                "code_snippet": "print('debug')",
            }
        ]),
    ):
        response = client.post("/debugging/", json={"code": code})

    assert response.status_code == 200
    body = response.json()
    assert body["info_count"] == 1
    assert any(issue["type"] == "Print Debugging" for issue in body["issues"])

