"""Unit tests for shared helper functions in backend/app/routers/share.py."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from app.routers import share
from fastapi import HTTPException


def test_parse_created_at_accepts_datetime_iso_and_sqlite_strings():
    now = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)
    assert share._parse_created_at(now) == now
    assert share._parse_created_at("2026-12-27T12:00:00+00:00") == now
    parsed_sqlite = share._parse_created_at("2026-12-27 12:00:00.123456")
    assert parsed_sqlite == datetime(2026, 12, 27, 12, 0, 0, 123456)


def test_parse_created_at_returns_none_for_invalid_inputs():
    assert share._parse_created_at("not-a-timestamp") is None
    assert share._parse_created_at(None) is None
    assert share._parse_created_at(12345) is None


def test_ensure_not_expired_normalizes_naive_timestamp():
    recent_naive = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
    normalized = share._ensure_not_expired(recent_naive)
    assert normalized.tzinfo == timezone.utc


def test_ensure_not_expired_raises_404_when_older_than_ttl():
    expired = datetime.now(timezone.utc) - timedelta(days=8)
    with pytest.raises(HTTPException) as exc_info:
        share._ensure_not_expired(expired)
    assert exc_info.value.status_code == 404
    assert "expired" in exc_info.value.detail.lower()


def test_build_share_record_serializes_fields():
    created_at = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)
    record = share._build_share_record(
        token="abc12345",
        user_id=7,
        action="analyze",
        code="print(1)",
        result_json='{"score": 99}',
        created_at=created_at,
    )
    assert record.id == "abc12345"
    assert record.user_id == 7
    assert record.action == "analyze"
    assert record.code == "print(1)"
    assert record.result == {"score": 99}
    assert record.created_at == created_at.isoformat()


def test_generate_unique_token_raises_500_when_collisions_exhaust_retries(
    monkeypatch,
):
    monkeypatch.setattr(share, "_find_share_by_token", lambda db, tok: object())
    with pytest.raises(HTTPException) as exc_info:
        share._generate_unique_token(MagicMock())
    assert exc_info.value.status_code == 500
    assert "Could not create share token" in exc_info.value.detail
