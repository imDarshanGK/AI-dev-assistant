"""Regression tests for the analyze router (v2 cache namespaces, streaming, and ZIP analysis)."""

from __future__ import annotations

import io
import json
import os
import sys
import zipfile
from unittest.mock import PropertyMock, patch

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import pytest  # noqa: E402
from app.main import app  # noqa: E402
from app.routers import analyze as analyze_router  # noqa: E402
from app.services.cache import cache  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

client = TestClient(app)


def _build_zip(entries: dict[str, str | bytes]) -> io.BytesIO:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    buf.seek(0)
    return buf


@pytest.fixture(autouse=True)
def _isolate_cache_and_llm():
    """Ensure deterministic rule-based execution and clean cache state per test."""
    cache.clear_memory()
    with (
        patch.object(
            type(analyze_router.llm_analysis_client),
            "enabled",
            new_callable=PropertyMock,
            return_value=False,
        ),
        patch.object(analyze_router, "correlate_vulnerabilities", return_value=[]),
        patch("app.services.cache.settings.cache_enabled", True),
        patch("app.services.cache.settings.cache_ttl_seconds", 300),
    ):
        yield
    cache.clear_memory()


def test_post_analyze_returns_full_analysis_and_cache_headers():
    """POST /analyze/ returns explain/debug/suggest payload and transitions X-Cache MISS -> HIT."""
    payload = {"code": "def add(a, b):\n    return a + b\n", "language": "python"}

    first = client.post("/analyze/", json=payload)
    assert first.status_code == 200
    assert first.headers.get("X-Cache") == "MISS"

    body = first.json()
    assert "explanation" in body
    assert "debugging" in body
    assert "suggestions" in body
    assert body["vulnerabilities"] == []

    second = client.post("/analyze/", json=payload)
    assert second.status_code == 200
    assert second.headers.get("X-Cache") == "HIT"
    assert second.json() == body


def test_post_analyze_honors_selected_javascript_and_reports_code_errors():
    mismatch = client.post(
        "/analyze/",
        json={"code": 'print("Hello world")', "language": "javascript"},
    )
    assert mismatch.status_code == 200
    mismatch_data = mismatch.json()
    assert mismatch_data["explanation"]["language"] == "JavaScript"
    assert any(
        issue["type"] == "Language Mismatch" and issue["severity"] == "error"
        for issue in mismatch_data["debugging"]["issues"]
    )

    invalid = client.post(
        "/analyze/",
        json={"code": '.log("Hello, World!");', "language": "javascript"},
    )
    assert invalid.status_code == 200
    invalid_data = invalid.json()
    assert invalid_data["explanation"]["language"] == "JavaScript"
    assert any(
        issue["type"] == "Syntax Error" and issue["severity"] == "error"
        for issue in invalid_data["debugging"]["issues"]
    )

    java = client.post(
        "/analyze/",
        json={"code": 'print("Hello world")', "language": "java"},
    )
    assert java.status_code == 200
    java_data = java.json()
    assert java_data["explanation"]["language"] == "Java"
    assert any(
        issue["type"] == "Language Mismatch" and issue["severity"] == "error"
        for issue in java_data["debugging"]["issues"]
    )


def test_post_analyze_separates_v2_cache_namespaces_by_mode():
    """Rule-based and hybrid modes use isolated analyze:v2:* cache namespaces."""
    payload = {"code": "x = 42\nprint(x)\n", "language": "python"}

    first = client.post("/analyze/", json=payload)
    assert first.status_code == 200
    assert first.headers.get("X-Cache") == "MISS"

    with patch.object(
        type(analyze_router.llm_analysis_client),
        "enabled",
        new_callable=PropertyMock,
        return_value=True,
    ):
        second = client.post("/analyze/", json=payload)
        assert second.status_code == 200
        assert second.headers.get("X-Cache") == "MISS"


def test_post_analyze_stream_emits_expected_sse_events():
    """POST /analyze/stream emits explanation, debugging, suggestions, and done events in order."""
    response = client.post(
        "/analyze/stream",
        json={
            "code": "def greet(name):\n    return f'Hi {name}'\n",
            "language": "python",
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")

    events = [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    event_types = [event["type"] for event in events]
    assert event_types == ["explanation", "debugging", "suggestions", "done"]
    assert events[-1]["provider"] == "rule-based"
    assert "analysis_time_ms" in events[-1]


def test_get_analyze_stream_success_and_whitespace_rejection():
    """GET /analyze/stream streams valid code and rejects whitespace-only queries."""
    bad = client.get("/analyze/stream", params={"code": "   "})
    assert bad.status_code == 400
    assert "whitespace" in bad.json()["detail"].lower()

    ok = client.get(
        "/analyze/stream",
        params={"code": "const total = 1 + 2;", "language": "javascript"},
    )
    assert ok.status_code == 200
    events = [
        json.loads(line.removeprefix("data: "))
        for line in ok.text.splitlines()
        if line.startswith("data: ")
    ]
    assert [e["type"] for e in events] == [
        "explanation",
        "debugging",
        "suggestions",
        "done",
    ]


def test_post_analyze_zip_valid_project_and_skipped_entries():
    """POST /analyze/zip/ analyzes valid source files, ignores build dirs, and reports skipped files."""
    archive = _build_zip(
        {
            "src/app.py": "def square(n):\n    return n * n\n",
            "src/helper.js": "export const inc = (x) => x + 1;\n",
            "node_modules/pkg/index.js": "module.exports = {};\n",
            "../evil.py": "print('traversal')\n",
            "README.md": "# Docs\n",
            "src/empty.py": "   \n",
        }
    )

    response = client.post(
        "/analyze/zip/",
        files={"file": ("project.zip", archive, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["file_count"] == 2
    assert {f["filename"] for f in data["files"]} == {"src/app.py", "src/helper.js"}
    assert data["grade"] in {"A", "B", "C", "D", "F"}
    assert 0 <= data["overall_project_score"] <= 100

    skipped_joined = "\n".join(data["skipped_files"])
    assert "unsafe path" in skipped_joined
    assert "unsupported file type" in skipped_joined
    assert "empty file" in skipped_joined


def test_post_analyze_zip_rejects_invalid_uploads():
    """POST /analyze/zip/ rejects non-zip extensions, corrupt archives, and empty archives."""
    non_zip = client.post(
        "/analyze/zip/",
        files={"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")},
    )
    assert non_zip.status_code == 400
    assert "Only .zip" in non_zip.json()["detail"]

    corrupt = client.post(
        "/analyze/zip/",
        files={"file": ("broken.zip", io.BytesIO(b"not-a-zip"), "application/zip")},
    )
    assert corrupt.status_code == 400
    assert "Invalid ZIP" in corrupt.json()["detail"]

    empty_archive = _build_zip({})
    empty_res = client.post(
        "/analyze/zip/",
        files={"file": ("empty.zip", empty_archive, "application/zip")},
    )
    assert empty_res.status_code == 400
    assert "does not contain any files" in empty_res.json()["detail"]


@pytest.mark.parametrize(
    "issues, expected_counts, expected_summary",
    [
        (
            [],
            (0, 0, 0),
            "✅ No issues detected!",
        ),
        (
            [
                {"severity": "error"},
                {"severity": "warning"},
                {"severity": "warning"},
                {"severity": "info"},
            ],
            (1, 2, 1),
            "Found 4 issue(s): 1 error(s), 2 warning(s), 1 info.",
        ),
    ],
)
def test_shared_debugging_report(issues, expected_counts, expected_summary):
    """Shared debugging reports preserve severity counts and summaries."""
    report = analyze_router.build_debugging_report("sample code", issues)

    assert report["issues"] == issues
    assert report["code"] == "sample code"
    assert report["clean"] == (not issues)
    assert report["summary"] == expected_summary
    assert (
        report["error_count"],
        report["warning_count"],
        report["info_count"],
    ) == expected_counts


def test_stream_debugging_preserves_response_shape():
    """Streaming debugging matches full analysis without the code field."""
    payload = {
        "code": "def divide():\n    return 1 / 0\n",
        "language": "python",
    }

    full = client.post("/analyze/", json=payload)
    stream = client.post("/analyze/stream", json=payload)

    assert full.status_code == 200
    assert stream.status_code == 200

    events = [
        json.loads(line.removeprefix("data: "))
        for line in stream.text.splitlines()
        if line.startswith("data: ")
    ]

    debugging = next(event["data"] for event in events if event["type"] == "debugging")
    expected = full.json()["debugging"].copy()
    expected.pop("code", None)

    assert "code" not in debugging
    assert debugging == expected
    assert events[-1]["provider"] == "rule-based"
    assert events[-1]["model"] == "qyverix-engine-v3"


def test_zip_preserves_engine_metadata_and_project_score():
    """ZIP analysis preserves metadata, source size, and aggregate scoring."""
    source = "print('hello')\n"
    archive = _build_zip({"main.py": source})

    response = client.post(
        "/analyze/zip/",
        files={"file": ("project.zip", archive, "application/zip")},
    )

    assert response.status_code == 200
    data = response.json()

    assert data["provider"] == "rule-based"
    assert data["model"] == "qyverix-engine-v3"
    assert data["file_count"] == 1
    assert data["total_size_bytes"] == len(source.encode("utf-8"))
    assert data["overall_project_score"] == round(
        data["files"][0]["analysis"]["suggestions"]["overall_score"]
    )
    assert "_deps" not in data["files"][0]


def test_zip_rejects_oversized_source_member():
    """The extracted ZIP helpers preserve decompression limits."""
    archive = _build_zip({"large.py": b"x" * (2 * 1024 * 1024 + 1)})

    response = client.post(
        "/analyze/zip/",
        files={"file": ("large.zip", archive, "application/zip")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "File 'large.py' exceeds 2MB limit after decompression"
    )


def test_zip_rejects_archive_without_readable_sources():
    """An archive containing only unsupported files remains invalid."""
    archive = _build_zip({"README.md": "# Documentation"})

    response = client.post(
        "/analyze/zip/",
        files={"file": ("docs.zip", archive, "application/zip")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "ZIP file does not contain readable source files"
    )
