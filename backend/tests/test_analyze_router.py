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


def test_post_analyze_zip_returns_repository_compass_from_uploaded_files():
    archive = _build_zip(
        {
            "src/main.py": "from .helper import run\n\ndef main():\n    return run()\n",
            "src/helper.py": "def run():\n    return True\n",
            "README.md": "# Project docs\n",
        }
    )

    response = client.post(
        "/analyze/zip/",
        files={"file": ("project.zip", archive, "application/zip")},
    )

    assert response.status_code == 200
    compass = response.json()["repository_compass"]
    assert compass["entry_points"] == ["src/main.py"]
    assert {item["path"] for item in compass["files"]} == {
        "src/main.py",
        "src/helper.py",
    }
    assert compass["relationships"] == [
        {
            "source": "src/main.py",
            "target": "src/helper.py",
            "line": 1,
            "kind": "import",
        }
    ]
    assert "No uploaded code was executed." in compass["scope_note"]


def test_post_analyze_zip_includes_dependency_inventory_and_sbom():
    archive = _build_zip(
        {
            "src/app.js": "const app = require('express');\n",
            "package-lock.json": json.dumps(
                {
                    "lockfileVersion": 3,
                    "packages": {
                        "": {"name": "sample"},
                        "node_modules/express": {"version": "4.18.2"},
                        "node_modules/@scope/tool": {"version": "1.2.3"},
                    },
                }
            ),
            "requirements.txt": "requests==2.32.3\nflask>=3.0\n",
            "dev/requirements.txt": "requests==2.32.3\n",
            "bad/package-lock.json": "{invalid json",
        }
    )

    response = client.post(
        "/analyze/zip/",
        files={"file": ("project.zip", archive, "application/zip")},
    )

    assert response.status_code == 200
    data = response.json()
    assert {(item["name"], item["version"]) for item in data["dependencies"]} == {
        ("express", "4.18.2"),
        ("@scope/tool", "1.2.3"),
        ("requests", "2.32.3"),
    }
    assert len(data["dependencies"]) == 3
    assert data["cyclonedx_sbom"]["bomFormat"] == "CycloneDX"
    assert len(data["cyclonedx_sbom"]["components"]) == 3
    assert not any(
        item.startswith(("package-lock.json (", "requirements.txt ("))
        for item in data["skipped_files"]
    )
    assert (
        "bad/package-lock.json (invalid dependency manifest)" in data["skipped_files"]
    )


def test_post_dependency_audit_queries_only_exact_package_coordinates():
    coordinates = [{"name": "requests", "version": "2.32.3", "ecosystem": "PyPI"}]
    osv_results = [
        {
            **coordinates[0],
            "advisories": [
                {
                    "id": "GHSA-test-1234",
                    "summary": "Test advisory",
                    "severity": "HIGH",
                    "aliases": ["CVE-2025-1234"],
                    "url": "https://osv.dev/vulnerability/GHSA-test-1234",
                }
            ],
        }
    ]
    with patch.object(
        analyze_router, "query_osv_dependencies", return_value=osv_results
    ) as query:
        response = client.post(
            "/analyze/dependencies/audit",
            json={"dependencies": coordinates},
        )

    assert response.status_code == 200
    assert response.json()["audited_count"] == 1
    assert response.json()["findings_count"] == 1
    assert response.json()["results"][0]["advisories"][0]["id"] == "GHSA-test-1234"
    query.assert_called_once_with(coordinates)


def test_post_dependency_audit_reports_osv_unavailable():
    with patch.object(
        analyze_router,
        "query_osv_dependencies",
        side_effect=analyze_router.OSVLookupError("OSV unavailable"),
    ):
        response = client.post(
            "/analyze/dependencies/audit",
            json={
                "dependencies": [
                    {"name": "requests", "version": "2.32.3", "ecosystem": "PyPI"}
                ]
            },
        )

    assert response.status_code == 503
    assert "no audit result was produced" in response.json()["detail"]


def test_post_dependency_audit_rejects_unsupported_or_oversized_batches():
    unsupported = client.post(
        "/analyze/dependencies/audit",
        json={
            "dependencies": [
                {"name": "requests", "version": "2.32.3", "ecosystem": "Maven"}
            ]
        },
    )
    oversized = client.post(
        "/analyze/dependencies/audit",
        json={
            "dependencies": [
                {"name": f"package-{index}", "version": "1.0.0", "ecosystem": "npm"}
                for index in range(501)
            ]
        },
    )

    assert unsupported.status_code == 422
    assert oversized.status_code == 422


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
