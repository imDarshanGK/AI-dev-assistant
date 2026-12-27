"""Tests for the request preparation shared by the analysis routers."""

from __future__ import annotations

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
from app.routers.shared import prepare_code_request  # noqa: E402
from app.schemas import CodeRequest  # noqa: E402

client = TestClient(app_main.app)

EMPTY_AFTER_SANITIZING = [
    "\x00",
    "\x1b[31m\x1b[0m",
    "   \x00\x1b[31m   ",
]


@pytest.fixture(autouse=True)
def reset_rate_limit():
    app_main._request_counts.clear()
    yield
    app_main._request_counts.clear()


def test_prepare_code_request_cleans_code_and_language_hint():
    req = CodeRequest(code="\x1b[31mx = 1\x00\x1b[0m", language="  python\x07  ")

    assert prepare_code_request(req) == ("x = 1", "python")


def test_prepare_code_request_allows_missing_language():
    assert prepare_code_request(CodeRequest(code="x = 1")) == ("x = 1", None)


@pytest.mark.parametrize("payload", EMPTY_AFTER_SANITIZING)
def test_prepare_code_request_rejects_empty_code(payload: str):
    with pytest.raises(HTTPException) as exc_info:
        prepare_code_request(CodeRequest(code=payload))

    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "code must not be empty"


@pytest.mark.parametrize("payload", EMPTY_AFTER_SANITIZING)
def test_explanation_rejects_code_empty_after_sanitization(payload: str):
    r = client.post("/explanation/", json={"code": payload})

    assert r.status_code == 422
    assert r.json()["detail"] == "code must not be empty"


def test_explanation_analyzes_sanitized_input():
    with (
        patch.object(
            explanation_router,
            "detect_language",
            wraps=explanation_router.detect_language,
        ) as mock_detect,
        patch.object(
            explanation_router,
            "run_explanation",
            wraps=explanation_router.run_explanation,
        ) as mock_explain,
    ):
        r = client.post(
            "/explanation/",
            json={
                "code": '\x1b[31mprint("hi\x00")\x1b[0m\n',
                "language": "  python\x07  ",
            },
        )

    assert r.status_code == 200
    mock_detect.assert_called_once_with('print("hi")', "python")
    mock_explain.assert_called_once_with('print("hi")', "Python")
