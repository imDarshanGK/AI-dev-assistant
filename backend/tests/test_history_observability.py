"""Tests for history router observability metrics and structured logging."""

from __future__ import annotations

import asyncio
import logging
import os
import sqlite3
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import main as app_main  # noqa: E402
from app.observability import (  # noqa: E402
    HISTORY_OPERATION_DURATION_SECONDS,
    HISTORY_OPERATIONS_TOTAL,
)
from app.services import database  # noqa: E402

client = TestClient(app_main.app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _isolated_history_db(monkeypatch, tmp_path):
    app_main._request_counts.clear()
    db_file = tmp_path / "history_observability.db"
    monkeypatch.setattr(database, "DB_PATH", str(db_file))
    asyncio.run(database.init_db())
    yield
    app_main._request_counts.clear()


def _counter_value(operation: str, result: str) -> float:
    return HISTORY_OPERATIONS_TOTAL.labels(
        operation=operation,
        result=result,
    )._value.get()


def _duration_count(operation: str) -> float:
    for metric in HISTORY_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name == "qyverixai_history_operation_duration_seconds_count"
                and sample.labels.get("operation") == operation
            ):
                return sample.value
    return 0.0


def test_history_crud_exposes_metrics_and_safe_logs(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    ops = (
        "save_entry",
        "count_entries",
        "get_entries",
        "search_entries",
        "get_entry",
        "delete_entry",
        "clear_entries",
    )
    before_counts = {op: _counter_value(op, "success") for op in ops}
    before_duration = _duration_count("save_entry")

    with caplog.at_level(logging.INFO, logger="app.routers.history"):
        save_res = client.post(
            "/history/",
            json={
                "code": "SECRET_HISTORY_SNIPPET = 999\n",
                "language": "Python",
                "score": 92,
                "issue_count": 0,
            },
        )
        assert save_res.status_code == 201
        entry_id = save_res.json()["id"]

        assert client.get("/history/").status_code == 200
        assert (
            client.get(
                "/history/search", params={"q": "SECRET_HISTORY_SNIPPET"}
            ).status_code
            == 200
        )
        assert client.get(f"/history/{entry_id}").status_code == 200
        assert client.delete(f"/history/{entry_id}").status_code == 200
        assert client.delete("/history/").status_code == 200

    for op in ops:
        assert _counter_value(op, "success") == before_counts[op] + 1
    assert _duration_count("save_entry") == before_duration + 1

    history_records = [
        rec for rec in caplog.records if rec.name == "app.routers.history"
    ]
    assert any(
        "history_operation_completed operation=save_entry result=success duration_ms="
        in rec.message
        for rec in history_records
    )
    assert all("SECRET_HISTORY_SNIPPET" not in rec.message for rec in history_records)

    metrics_res = client.get("/metrics")
    assert metrics_res.status_code == 200
    assert "qyverixai_history_operations_total" in metrics_res.text
    assert "qyverixai_history_operation_duration_seconds" in metrics_res.text


def test_history_not_found_and_db_error_metrics(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    before_get_missing = _counter_value("get_entry", "not_found")
    before_del_missing = _counter_value("delete_entry", "not_found")
    before_db_err = _counter_value("save_entry", "db_error")

    assert client.get("/history/999999").status_code == 404
    assert client.delete("/history/999999").status_code == 404
    assert _counter_value("get_entry", "not_found") == before_get_missing + 1
    assert _counter_value("delete_entry", "not_found") == before_del_missing + 1

    async def _fail_save(**_kwargs):
        raise sqlite3.OperationalError("simulated lock")

    monkeypatch.setattr(database, "save_entry", _fail_save)

    with caplog.at_level(logging.ERROR, logger="app.routers.history"):
        err_res = client.post(
            "/history/",
            json={"code": "x = 1", "language": "Python"},
        )

    assert err_res.status_code == 503
    assert _counter_value("save_entry", "db_error") == before_db_err + 1
    assert any(
        "history_db_operation_failed operation=save_entry error_type=OperationalError"
        in rec.message
        for rec in caplog.records
    )


def test_history_metrics_disabled_skips_prometheus(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")

    before = _counter_value("save_entry", "success")
    before_duration = _duration_count("save_entry")

    res = client.post(
        "/history/",
        json={"code": "print(1)", "language": "Python"},
    )
    assert res.status_code == 201
    assert _counter_value("save_entry", "success") == before
    assert _duration_count("save_entry") == before_duration
    assert client.get("/metrics").status_code == 404
