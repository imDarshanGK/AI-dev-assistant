"""Tests for structured error handling in backend/app/routers/history.py."""

from __future__ import annotations

import logging
import sqlite3

import pytest
from app.main import app
from app.services import database
from fastapi.testclient import TestClient

client = TestClient(app)


@pytest.mark.parametrize(
    ("method", "path", "json_body", "db_attr", "expected_op", "exc"),
    [
        (
            "POST",
            "/history/",
            {"code": "print('hi')", "language": "Python", "score": 90},
            "save_entry",
            "save_entry",
            sqlite3.OperationalError("database is locked: /var/private/history.db"),
        ),
        (
            "GET",
            "/history/search?q=print",
            None,
            "search_entries",
            "search_entries",
            sqlite3.DatabaseError("malformed disk image"),
        ),
        (
            "GET",
            "/history/",
            None,
            "count_entries",
            "count_entries",
            OSError("I/O failure on /mnt/data/history.db"),
        ),
        (
            "GET",
            "/history/",
            None,
            "get_entries",
            "get_entries",
            sqlite3.OperationalError("no such table: history"),
        ),
        (
            "GET",
            "/history/1",
            None,
            "get_entry",
            "get_entry",
            sqlite3.OperationalError("disk full"),
        ),
        (
            "DELETE",
            "/history/",
            None,
            "clear_entries",
            "clear_entries",
            OSError("permission denied"),
        ),
        (
            "DELETE",
            "/history/1",
            None,
            "delete_entry",
            "delete_entry",
            sqlite3.OperationalError("readonly database"),
        ),
    ],
)
def test_history_routes_map_db_errors_to_503_without_leaking_details(
    monkeypatch, caplog, method, path, json_body, db_attr, expected_op, exc
):
    if db_attr == "get_entries":

        async def _count_ok():
            return 3

        monkeypatch.setattr(database, "count_entries", _count_ok)

    async def _fail(*_args, **_kwargs):
        raise exc

    monkeypatch.setattr(database, db_attr, _fail)

    with caplog.at_level(logging.ERROR, logger="app.routers.history"):
        response = client.request(method, path, json=json_body)

    assert response.status_code == 503
    body = response.json()
    assert body == {"detail": "History database is temporarily unavailable."}
    assert "/var/private" not in response.text
    assert "/mnt/data" not in response.text
    assert any(
        "history_db_operation_failed" in rec.message
        and f"operation={expected_op}" in rec.message
        and type(exc).__name__ in rec.message
        for rec in caplog.records
    )


def test_history_get_and_delete_preserve_404_when_missing(monkeypatch):
    async def _none(_entry_id):
        return None

    async def _false(_entry_id):
        return False

    monkeypatch.setattr(database, "get_entry", _none)
    monkeypatch.setattr(database, "delete_entry", _false)

    get_resp = client.get("/history/12345")
    del_resp = client.delete("/history/12345")

    assert get_resp.status_code == 404
    assert get_resp.json()["detail"] == "History entry not found."
    assert del_resp.status_code == 404
    assert del_resp.json()["detail"] == "History entry not found."
