"""Unit tests for shared helpers extracted in backend/app/routers/history.py."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.observability import HISTORY_OPERATIONS_TOTAL  # noqa: E402
from app.routers import history as history_router  # noqa: E402


def test_run_required_history_op_returns_truthy_result():
    async def _found():
        return {"id": 42}

    result = asyncio.run(history_router._run_required_history_op("get_entry", _found()))
    assert result == {"id": 42}


def test_run_required_history_op_raises_404_and_increments_metric(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = HISTORY_OPERATIONS_TOTAL.labels(
        operation="get_entry", result="not_found"
    )._value.get()

    async def _missing():
        return None

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(history_router._run_required_history_op("get_entry", _missing()))

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "History entry not found."
    after = HISTORY_OPERATIONS_TOTAL.labels(
        operation="get_entry", result="not_found"
    )._value.get()
    assert after == before + 1


def test_run_required_history_op_maps_sqlite_error_to_503():
    async def _broken():
        raise sqlite3.OperationalError("simulated lock")

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(history_router._run_required_history_op("delete_entry", _broken()))

    assert exc_info.value.status_code == 503


def test_history_detail_response_inherits_history_entry_fields():
    assert issubclass(history_router.HistoryDetailResponse, history_router.HistoryEntry)
    detail = history_router.HistoryDetailResponse(
        id=1,
        code_hash="abc",
        language="Python",
        score=95,
        issue_count=0,
        timestamp="2026-12-29T00:00:00Z",
        code_preview="x = 1",
        code="x = 1",
        result_json='{"ok": true}',
    )
    assert detail.id == 1
    assert detail.code == "x = 1"
