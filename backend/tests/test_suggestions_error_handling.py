"""Error-handling tests for the suggestions router (POST /suggestions/)."""

from __future__ import annotations

import logging
import os
import sys
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app import main as app_main  # noqa: E402
from app.routers import suggestions as suggestions_router  # noqa: E402

client = TestClient(app_main.app)

SAMPLE_PYTHON = "def greet():\n    return 'hi'\n"


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    app_main._request_counts.clear()
    yield
    app_main._request_counts.clear()


def test_suggestions_returns_500_without_leaking_on_detect_language_error(caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.suggestions"),
        patch.object(
            suggestions_router,
            "detect_language",
            side_effect=RuntimeError("SECRET_INTERNAL_DSN"),
        ),
    ):
        response = client.post("/suggestions/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate improvement suggestions."}
    assert "SECRET_INTERNAL_DSN" not in response.text
    assert any("suggestions_failed" in r.message for r in caplog.records)


def test_suggestions_returns_500_without_leaking_on_run_suggestions_error():
    with patch.object(
        suggestions_router,
        "run_suggestions",
        side_effect=RuntimeError("PRIVATE_TRACE_DETAIL"),
    ):
        response = client.post("/suggestions/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate improvement suggestions."}
    assert "PRIVATE_TRACE_DETAIL" not in response.text


def test_suggestions_returns_504_on_timeout(caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.suggestions"),
        patch.object(
            suggestions_router,
            "run_suggestions",
            side_effect=TimeoutError("INTERNAL_WORKER_TIMEOUT"),
        ),
    ):
        response = client.post("/suggestions/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 504
    assert response.json() == {"detail": "Suggestions analysis timed out."}
    assert "INTERNAL_WORKER_TIMEOUT" not in response.text
    assert any("suggestions_timed_out" in r.message for r in caplog.records)


def test_suggestions_returns_422_on_value_error(caplog):
    with (
        caplog.at_level(logging.WARNING, logger="app.routers.suggestions"),
        patch.object(
            suggestions_router,
            "run_suggestions",
            side_effect=ValueError(""),
        ),
    ):
        response = client.post("/suggestions/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid input for suggestions analysis."}
    assert any("suggestions_invalid_input" in r.message for r in caplog.records)


def test_suggestions_preserves_http_exception():
    with patch.object(
        suggestions_router,
        "detect_language",
        side_effect=HTTPException(status_code=503, detail="Engine unavailable"),
    ):
        response = client.post("/suggestions/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 503
    assert response.json() == {"detail": "Engine unavailable"}


@pytest.mark.parametrize("bad_result", [None, "not-a-dict", []])
def test_suggestions_returns_500_on_invalid_response_shape(bad_result, caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.suggestions"),
        patch.object(
            suggestions_router,
            "run_suggestions",
            return_value=bad_result,
        ),
    ):
        response = client.post("/suggestions/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate improvement suggestions."}
    assert any(
        "suggestions_invalid_response_shape" in r.message for r in caplog.records
    )


def test_suggestions_logs_empty_code_rejection(caplog):
    with caplog.at_level(logging.WARNING, logger="app.routers.suggestions"):
        response = client.post("/suggestions/", json={"code": "\x1b[31m\x1b[0m"})

    assert response.status_code == 422
    assert response.json() == {"detail": "code must not be empty"}
    assert any(
        "suggestions_request_rejected reason=empty_code" in r.message
        for r in caplog.records
    )
