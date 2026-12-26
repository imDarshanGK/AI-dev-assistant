"""Input validation and sanitization tests for POST /explanation/."""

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
from app.routers import explanation as explanation_router  # noqa: E402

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
def test_explanation_rejects_code_empty_after_sanitization(payload: str):
    r = client.post("/explanation/", json={"code": payload})
    assert r.status_code == 422
    assert r.json()["detail"] == "code must not be empty"


def test_explanation_strips_null_bytes_and_ansi_before_analysis(monkeypatch):
    seen: list[tuple[str, str | None]] = []

    def fake_detect(code: str, language: str | None = None) -> str:
        seen.append((code, language))
        return "Python"

    monkeypatch.setattr(explanation_router, "detect_language", fake_detect)

    dirty_code = "\x1b[31mdef add(a, b):\n    return a + b\x00\x1b[0m\n"
    r = client.post(
        "/explanation/",
        json={"code": dirty_code, "language": "  python\x07\x1b[31m  "},
    )
    assert r.status_code == 200
    assert seen == [("def add(a, b):\n    return a + b", "python")]
    raw = json.dumps(r.json())
    assert "\\u0000" not in raw
    assert "\\u001b" not in raw


def test_explanation_normalizes_blank_language_hint_to_none(monkeypatch):
    seen: list[str | None] = []

    def fake_detect(code: str, language: str | None = None) -> str:
        seen.append(language)
        return "Python"

    monkeypatch.setattr(explanation_router, "detect_language", fake_detect)

    r = client.post(
        "/explanation/",
        json={"code": "def f():\n    return 1\n", "language": "   \x07\x1b[31m  "},
    )
    assert r.status_code == 200
    assert seen == [None]
