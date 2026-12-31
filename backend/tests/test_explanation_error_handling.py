"""Error-handling tests for the explanation router (POST /explanation/)."""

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
from app.routers import explanation as explanation_router  # noqa: E402

client = TestClient(app_main.app)

SAMPLE_PYTHON = "def add(a, b):\n    return a + b\n"


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    app_main._request_counts.clear()
    yield
    app_main._request_counts.clear()


def test_explanation_returns_504_on_timeout(caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.explanation"),
        patch.object(
            explanation_router,
            "run_explanation",
            side_effect=TimeoutError("INTERNAL_EXPLAIN_TIMEOUT"),
        ),
    ):
        response = client.post("/explanation/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 504
    assert response.json() == {"detail": "Explanation analysis timed out."}
    assert "INTERNAL_EXPLAIN_TIMEOUT" not in response.text
    assert any("explanation_timed_out" in r.message for r in caplog.records)


def test_explanation_returns_422_on_value_error(caplog):
    with (
        caplog.at_level(logging.WARNING, logger="app.routers.explanation"),
        patch.object(
            explanation_router,
            "run_explanation",
            side_effect=ValueError(""),
        ),
    ):
        response = client.post("/explanation/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid input for explanation analysis."}
    assert any("explanation_invalid_input" in r.message for r in caplog.records)


def test_explanation_preserves_http_exception():
    with patch.object(
        explanation_router,
        "detect_language",
        side_effect=HTTPException(status_code=503, detail="Service overloaded"),
    ):
        response = client.post("/explanation/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 503
    assert response.json() == {"detail": "Service overloaded"}


def test_explanation_does_not_leak_internal_error_message(caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.explanation"),
        patch.object(
            explanation_router,
            "run_explanation",
            side_effect=RuntimeError("SECRET_EXPLAIN_DSN"),
        ),
    ):
        response = client.post("/explanation/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate code explanation."}
    assert "SECRET_EXPLAIN_DSN" not in response.text
    assert any("explanation_failed" in r.message for r in caplog.records)


@pytest.mark.parametrize("bad_result", [None, "invalid", []])
def test_explanation_returns_500_on_invalid_response_shape(bad_result, caplog):
    with (
        caplog.at_level(logging.ERROR, logger="app.routers.explanation"),
        patch.object(
            explanation_router,
            "run_explanation",
            return_value=bad_result,
        ),
    ):
        response = client.post("/explanation/", json={"code": SAMPLE_PYTHON})

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate code explanation."}
    assert any(
        "explanation_invalid_response_shape" in r.message for r in caplog.records
    )


def test_explanation_logs_empty_code_rejection(caplog):
    with caplog.at_level(logging.WARNING, logger="app.routers.explanation"):
        response = client.post("/explanation/", json={"code": "\x1b[31m\x1b[0m"})

    assert response.status_code == 422
    assert response.json() == {"detail": "code must not be empty"}
    assert any(
        "explanation_request_rejected reason=empty_code" in r.message
        for r in caplog.records
    )
