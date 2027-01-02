"""Unit tests for shared helper functions in backend/app/routers/analyze.py."""

from __future__ import annotations

import json

import pytest
from app.routers import analyze as analyze_router
from fastapi import HTTPException


def test_prepare_code_request_sanitizes_and_rejects_blank():
    code, lang = analyze_router._prepare_code_request("print(1)", " python ")
    assert code == "print(1)"
    assert lang == "python"

    with pytest.raises(HTTPException) as exc_422:
        analyze_router._prepare_code_request("   \n  ", None)
    assert exc_422.value.status_code == 422

    with pytest.raises(HTTPException) as exc_400:
        analyze_router._prepare_code_request("   ", None, empty_status=400)
    assert exc_400.value.status_code == 400


def test_sse_event_formats_json_data_frame():
    frame = analyze_router._sse_event({"type": "done", "ok": True})
    assert frame.startswith("data: ")
    assert frame.endswith("\n\n")
    assert json.loads(frame.removeprefix("data: ").strip()) == {
        "type": "done",
        "ok": True,
    }


def test_build_debugging_summary_counts_severities_and_clean_flag():
    clean = analyze_router._build_debugging_summary([])
    assert clean["clean"] is True
    assert clean["error_count"] == 0
    assert "No issues detected" in clean["summary"]

    issues = [
        {"severity": "error"},
        {"severity": "warning"},
        {"severity": "warning"},
        {"severity": "info"},
    ]
    report = analyze_router._build_debugging_summary(issues)
    assert report["clean"] is False
    assert report["error_count"] == 1
    assert report["warning_count"] == 2
    assert report["info_count"] == 1
    assert "4 issue(s)" in report["summary"]
