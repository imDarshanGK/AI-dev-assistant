"""Parameterized input validation tests for the analyze router."""

from __future__ import annotations

import json
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import analyze as analyze_router  # noqa: E402
from app.schemas import MAX_CODE_CHARS  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(app)


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize(
    "bad_code",
    [
        "",
        "   ",
        "\n\t  \n",
        "\x00\x1b[31m   ",
    ],
)
def test_analyze_stream_rejects_empty_and_whitespace_before_streaming(
    method: str, bad_code: str
):
    """Empty, whitespace-only, and control-noise-only inputs fail before _stream_analysis runs."""
    with patch.object(
        analyze_router, "_stream_analysis", wraps=analyze_router._stream_analysis
    ) as stream_spy:
        if method == "GET":
            response = client.get("/analyze/stream", params={"code": bad_code})
            assert response.status_code == 400
            assert "whitespace" in response.json()["detail"].lower()
        else:
            response = client.post("/analyze/stream", json={"code": bad_code})
            assert response.status_code == 422
            assert "detail" in response.json()

        stream_spy.assert_not_called()


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_analyze_stream_accepts_exact_max_length_and_rejects_over_limit(method: str):
    """Inputs of exactly 50,000 chars stream normally; 50,001 chars are rejected before streaming."""
    at_limit = "x" * MAX_CODE_CHARS
    over_limit = "x" * (MAX_CODE_CHARS + 1)

    async def _fake_stream(code: str, language_hint: str | None):
        yield f"data: {json.dumps({'type': 'done', 'length': len(code)})}\n\n"

    with patch.object(
        analyze_router, "_stream_analysis", side_effect=_fake_stream
    ) as stream_mock:
        if method == "GET":
            ok = client.get(
                "/analyze/stream", params={"code": at_limit, "language": "python"}
            )
            bad = client.get(
                "/analyze/stream", params={"code": over_limit, "language": "python"}
            )
        else:
            ok = client.post(
                "/analyze/stream", json={"code": at_limit, "language": "python"}
            )
            bad = client.post(
                "/analyze/stream", json={"code": over_limit, "language": "python"}
            )

        assert ok.status_code == 200
        assert ok.headers["content-type"].startswith("text/event-stream")
        assert json.loads(ok.text.strip().removeprefix("data: ")) == {
            "type": "done",
            "length": MAX_CODE_CHARS,
        }

        assert bad.status_code == 422
        assert "detail" in bad.json()
        assert stream_mock.call_count == 1


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_analyze_stream_preserves_meaningful_indentation(method: str):
    """Leading indentation in valid code snippets is preserved across GET and POST /analyze/stream."""
    indented_code = "    def greet(name):\n        return f'Hi {name}'\n"
    captured: list[tuple[str, str | None]] = []
    original_stream = analyze_router._stream_analysis

    async def _capturing_stream(code: str, language_hint: str | None):
        captured.append((code, language_hint))
        async for chunk in original_stream(code, language_hint):
            yield chunk

    with patch.object(
        analyze_router, "_stream_analysis", side_effect=_capturing_stream
    ):
        if method == "GET":
            response = client.get(
                "/analyze/stream",
                params={"code": indented_code, "language": "python"},
            )
        else:
            response = client.post(
                "/analyze/stream",
                json={"code": indented_code, "language": "python"},
            )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert captured == [(indented_code, "python")]

    events = [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    assert [e["type"] for e in events] == [
        "explanation",
        "debugging",
        "suggestions",
        "done",
    ]


@pytest.mark.parametrize(
    "bad_code",
    [
        "",
        "   ",
        "\n\t  \n",
        "\x00",
        "\x1b[31m\x1b[0m",
        "\x00\x1b[31m   ",
    ],
)
def test_post_analyze_rejects_empty_and_control_noise_code(bad_code: str):
    """POST /analyze/ rejects empty, whitespace, and control-noise-only code inputs."""
    response = client.post("/analyze/", json={"code": bad_code})
    assert response.status_code == 422
    assert "detail" in response.json()


def test_post_analyze_sanitizes_null_bytes_ansi_and_language_hint():
    """POST /analyze/ strips null bytes and ANSI sequences before caching and analysis."""
    dirty_code = "\x1b[31mdef add(a, b):\n    return a + b\x00\x1b[0m\n"
    response = client.post(
        "/analyze/",
        json={"code": dirty_code, "language": "  python\x07\x1b[31m  "},
    )
    assert response.status_code == 200
    raw = json.dumps(response.json())
    assert "\\u0000" not in raw
    assert "\\u001b" not in raw
    assert response.json()["explanation"]["language"] == "Python"
