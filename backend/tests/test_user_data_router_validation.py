"""Focused input-validation tests for user_data router helpers (#1290)."""

import pytest
from app.routers.user_data import (
    _MAX_ACTION_LEN,
    _MAX_RESULT_JSON_BYTES,
    _require_non_empty_text,
    _validate_result_json,
)
from fastapi import HTTPException


def test_require_non_empty_text_trims_valid_value():
    assert (
        _require_non_empty_text("  debugging  ", "action", _MAX_ACTION_LEN)
        == "debugging"
    )


@pytest.mark.parametrize("bad_value", [None, "", "   ", 123])
def test_require_non_empty_text_rejects_missing_or_blank(bad_value):
    with pytest.raises(HTTPException) as exc_info:
        _require_non_empty_text(bad_value, "action", _MAX_ACTION_LEN)
    assert exc_info.value.status_code == 422


def test_require_non_empty_text_rejects_over_max_length():
    with pytest.raises(HTTPException) as exc_info:
        _require_non_empty_text("a" * (_MAX_ACTION_LEN + 1), "action", _MAX_ACTION_LEN)
    assert exc_info.value.status_code == 422


def test_validate_result_json_accepts_valid_json():
    assert _validate_result_json('  {"score": 90}  ') == '{"score": 90}'


@pytest.mark.parametrize("bad_json", [None, "", "   ", "{bad json", '{"x": NaN}'])
def test_validate_result_json_rejects_malformed_or_nan(bad_json):
    with pytest.raises(HTTPException) as exc_info:
        _validate_result_json(bad_json)
    assert exc_info.value.status_code == 422


def test_validate_result_json_rejects_oversized_payload():
    oversized = '{"k": "' + ("x" * _MAX_RESULT_JSON_BYTES) + '"}'
    with pytest.raises(HTTPException) as exc_info:
        _validate_result_json(oversized)
    assert exc_info.value.status_code == 422
