"""Input validation and sanitization tests for POST /debugging/."""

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

from app import main as app_main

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
def test_debugging_rejects_code_empty_after_sanitization(payload: str):
    r = client.post("/debugging/", json={"code": payload})
    assert r.status_code == 422
    assert r.json()["detail"] == "code must not be empty"


def test_debugging_strips_null_bytes_and_ansi_from_code_and_response():
    dirty_code = '\x1b[31mx = eval("1\x00")\x1b[0m\n'
    r = client.post("/debugging/", json={"code": dirty_code, "language": "python"})
    assert r.status_code == 200
    body = r.json()
    assert "\x00" not in body["code"]
    assert "\x1b" not in body["code"]
    raw = json.dumps(body)
    assert "\\u0000" not in raw
    assert "\\u001b" not in raw
    assert "Eval Usage" in [issue["type"] for issue in body["issues"]]


def test_debugging_sanitizes_language_hint():
    r = client.post(
        "/debugging/",
        json={"code": "x = eval(user_input)", "language": "  python\x07\x1b[31m  "},
    )
    assert r.status_code == 200
    assert "Eval Usage" in [issue["type"] for issue in r.json()["issues"]]


@pytest.mark.parametrize("field", ["code", "language"])
def test_debugging_rejects_invalid_unicode(field):
    payload = {"code": "print(1)", "language": "python"}
    payload[field] = "\ud800"

    response = client.post(
        "/debugging/",
        content=json.dumps(payload, ensure_ascii=True),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == f"{field} must contain valid Unicode"


def test_debugging_accepts_valid_unicode():
    response = client.post(
        "/debugging/",
        json={"code": "print('नमस्ते')", "language": "python"},
    )
    assert response.status_code == 200
