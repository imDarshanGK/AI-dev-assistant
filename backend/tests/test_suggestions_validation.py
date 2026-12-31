"""Input validation and sanitization tests for POST /suggestions/."""

from __future__ import annotations

import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app import main as app_main  # noqa: E402

client = TestClient(app_main.app)


@pytest.fixture(autouse=True)
def reset_rate_limit():
    app_main._request_counts.clear()
    yield
    app_main._request_counts.clear()


@pytest.mark.parametrize(
    "payload",
    [
        "\x00",
        "\x1b[31m\x1b[0m",
        "   \x00\x1b[31m   ",
    ],
)
def test_suggestions_rejects_code_empty_after_sanitization(payload: str):
    r = client.post("/suggestions/", json={"code": payload})
    assert r.status_code == 422
    assert r.json()["detail"] == "code must not be empty"


def test_suggestions_strips_null_bytes_and_ansi_from_code_and_response():
    dirty_code = '\x1b[31mprint("hi\x00")\x1b[0m\n'
    r = client.post("/suggestions/", json={"code": dirty_code, "language": "python"})
    assert r.status_code == 200
    raw = json.dumps(r.json())
    assert "\\u0000" not in raw
    assert "\\u001b" not in raw


def test_suggestions_sanitizes_language_hint():
    r = client.post(
        "/suggestions/",
        json={"code": 'print("hello")', "language": "  python\x07\x1b[31m  "},
    )
    assert r.status_code == 200
    categories = [item["category"] for item in r.json()["suggestions"]]
    assert "Observability" in categories


def test_suggestions_ignores_unsupported_language_hint():
    r = client.post(
        "/suggestions/",
        json={"code": "def add(a, b):\n    return a + b\n", "language": "brainfuck"},
    )
    assert r.status_code == 200
    assert "overall_score" in r.json()
