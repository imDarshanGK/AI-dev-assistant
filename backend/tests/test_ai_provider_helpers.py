"""Unit tests for shared helpers extracted in backend/app/services/ai_provider.py."""

from __future__ import annotations

import logging
import os
import sys
import time

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.services import ai_provider  # noqa: E402


def test_parse_numeric_guards_blanks_booleans_nan_and_bounds():
    assert ai_provider._parse_numeric(" 5 ", int, 3, minimum=0) == 5
    assert ai_provider._parse_numeric("   ", int, 3, minimum=0) == 3
    assert ai_provider._parse_numeric(None, float, 1.5, minimum=0.0) == 1.5
    assert ai_provider._parse_numeric(True, float, 1.5, minimum=0.0) == 1.5
    assert ai_provider._parse_numeric("nan", float, 1.5, minimum=0.0) == 1.5
    assert (
        ai_provider._parse_numeric("0", float, 30.0, minimum=0.0, strict_positive=True)
        == 30.0
    )
    assert ai_provider._parse_numeric("0", float, 1.0, minimum=0.0) == 0.0
    assert ai_provider._parse_numeric("-1", int, 2, minimum=0) == 2
    assert ai_provider._parse_timeout_seconds(" 12.5 ") == 12.5
    assert ai_provider._parse_timeout_seconds(False, 30.0) == 30.0


def test_validate_prompts_accepts_strings_and_rejects_invalid():
    ai_provider._validate_prompts("sys", "usr")

    for bad in (None, "", "   ", 123):
        with pytest.raises(HTTPException) as exc_info:
            ai_provider._validate_prompts(bad, "usr")
        assert exc_info.value.status_code == 422
        assert exc_info.value.detail == "system must be a non-empty string"

        with pytest.raises(HTTPException) as exc_info2:
            ai_provider._validate_prompts("sys", bad)
        assert exc_info2.value.status_code == 422
        assert exc_info2.value.detail == "user must be a non-empty string"


def test_log_and_map_failure_emits_structured_metadata_for_both_modes(caplog):
    with caplog.at_level(logging.ERROR, logger="ai_provider"):
        pre_loop = ai_provider._log_and_map_failure(
            "openai",
            "configuration_error",
            "invalid url check",
            retry_suggestion="fix base url",
        )
        in_loop = ai_provider._log_and_map_failure(
            "groq",
            "invalid_response",
            "bad json check",
            attempt=1,
            start_time=time.time(),
            status_code=200,
        )

    assert pre_loop["success"] is False
    assert pre_loop["provider"] == "openai"
    assert pre_loop["failure_type"] == "configuration_error"
    assert in_loop["success"] is False
    assert in_loop["provider"] == "groq"
    assert in_loop["failure_type"] == "invalid_response"
    assert len(caplog.records) == 2
    assert caplog.records[0].failure_type == "configuration_error"
    assert caplog.records[1].attempt == 2
    assert caplog.records[1].status_code == 200
