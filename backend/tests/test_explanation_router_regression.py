"""Regression tests for the explanation router (POST /explanation/)."""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app.main import app  # noqa: E402
from app.routers import explanation as explanation_router  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(app)

SAMPLE_PYTHON = """def add(a, b):
    return a + b
"""


def test_explanation_returns_expected_response_fields():
    response = client.post("/explanation/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 200
    body = response.json()
    assert body["language"] == "Python"
    assert isinstance(body["summary"], str) and body["summary"]
    assert isinstance(body["key_points"], list)
    assert body["line_count"] >= 1
    assert body["function_count"] >= 1
    assert body["class_count"] >= 0
    assert body["cyclomatic_complexity"] >= 1
    assert "complexity" in body
    assert "complexity_risk" in body


def test_explanation_passes_language_hint_and_detected_lang_to_service():
    fake_result = {
        "language": "JavaScript",
        "summary": "Logs a greeting.",
        "key_points": ["Calls console.log"],
        "complexity": "low",
        "line_count": 1,
        "function_count": 0,
        "class_count": 0,
        "cyclomatic_complexity": 1,
        "complexity_risk": "low",
    }
    with (
        patch.object(
            explanation_router, "detect_language", return_value="JavaScript"
        ) as mock_detect,
        patch.object(
            explanation_router, "run_explanation", return_value=fake_result
        ) as mock_explain,
    ):
        response = client.post(
            "/explanation/",
            json={"code": "console.log('hi')", "language": "js"},
        )

    assert response.status_code == 200
    assert response.json() == fake_result
    mock_detect.assert_called_once_with("console.log('hi')", "js")
    mock_explain.assert_called_once_with("console.log('hi')", "JavaScript")


def test_explanation_rejects_missing_code():
    response = client.post("/explanation/", json={})
    assert response.status_code == 422


def test_explanation_rejects_non_string_code():
    response = client.post("/explanation/", json={"code": 123})
    assert response.status_code == 422


def test_explanation_rejects_whitespace_only_code():
    response = client.post(
        "/explanation/",
        json={"code": "   \n\t  "},
    )

    assert response.status_code == 422
    assert "detail" in response.json()


def test_explanation_returns_500_when_detect_language_raises():
    with patch.object(
        explanation_router, "detect_language", side_effect=RuntimeError("boom")
    ):
        response = client.post("/explanation/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate code explanation."}


def test_explanation_returns_500_when_run_explanation_raises():
    with patch.object(
        explanation_router, "run_explanation", side_effect=RuntimeError("boom")
    ):
        response = client.post("/explanation/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate code explanation."}
