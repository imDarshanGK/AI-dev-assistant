"""Tests for error handling in the suggestions router."""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app.main import app  # noqa: E402
from app.routers import suggestions as suggestions_router  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(app)

SAMPLE_CODE = "def add(a, b):\n    return a + b\n"


def test_suggestions_returns_500_when_detect_language_raises():
    with patch.object(
        suggestions_router, "detect_language", side_effect=RuntimeError("boom")
    ):
        response = client.post("/suggestions/", json={"code": SAMPLE_CODE})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate code suggestions."}


def test_suggestions_returns_500_when_run_suggestions_raises():
    with patch.object(
        suggestions_router, "run_suggestions", side_effect=RuntimeError("boom")
    ):
        response = client.post("/suggestions/", json={"code": SAMPLE_CODE})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate code suggestions."}


def test_suggestions_preserves_successful_response():
    expected = {
        "suggestions": [],
        "overall_score": 90,
        "grade": "A",
        "next_step": "Keep up the good work.",
        "dependencies": [],
    }

    with (
        patch.object(
            suggestions_router, "detect_language", return_value="Python"
        ) as mock_detect,
        patch.object(
            suggestions_router, "run_suggestions", return_value=expected
        ) as mock_suggestions,
    ):
        response = client.post(
            "/suggestions/",
            json={"code": SAMPLE_CODE, "language": "python"},
        )

    assert response.status_code == 200
    assert response.json() == expected
    mock_detect.assert_called_once_with(SAMPLE_CODE.strip(), "python")
    mock_suggestions.assert_called_once_with(SAMPLE_CODE.strip(), "Python")


def test_suggestions_rejects_missing_code():
    response = client.post("/suggestions/", json={})

    assert response.status_code == 422


def test_suggestions_rejects_empty_code():
    response = client.post("/suggestions/", json={"code": "   "})

    assert response.status_code == 422
