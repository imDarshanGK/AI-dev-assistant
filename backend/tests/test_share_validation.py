"""Focused input-validation tests for the share router (#1278)."""

import pytest
from app.routers.share import (
    _MAX_ACTION_LEN,
    _MAX_RESULT_JSON_BYTES,
    _MAX_TOKEN_LEN,
    _require_non_empty_text,
    _validate_result_payload,
    _validate_token,
)
from fastapi import HTTPException


def test_require_non_empty_text_trims_valid_value():
    assert _require_non_empty_text("  share  ", "action", _MAX_ACTION_LEN) == "share"


@pytest.mark.parametrize("bad_value", [None, "", "   ", 123])
def test_require_non_empty_text_rejects_missing_or_blank(bad_value):
    with pytest.raises(HTTPException) as exc_info:
        _require_non_empty_text(bad_value, "action", _MAX_ACTION_LEN)
    assert exc_info.value.status_code == 422


def test_require_non_empty_text_rejects_over_max_length():
    with pytest.raises(HTTPException) as exc_info:
        _require_non_empty_text("a" * (_MAX_ACTION_LEN + 1), "action", _MAX_ACTION_LEN)
    assert exc_info.value.status_code == 422


def test_validate_token_trims_valid_token():
    assert _validate_token("  Abc_123-xyz  ") == "Abc_123-xyz"


@pytest.mark.parametrize(
    "bad_token", [None, "", "   ", "bad token", "bad$token", "a" * (_MAX_TOKEN_LEN + 1)]
)
def test_validate_token_rejects_invalid_or_oversized(bad_token):
    with pytest.raises(HTTPException) as exc_info:
        _validate_token(bad_token)
    assert exc_info.value.status_code == 422


def test_validate_result_payload_accepts_valid_dict():
    assert _validate_result_payload({"score": 95}) == '{"score": 95}'


@pytest.mark.parametrize("bad_result", [None, "not-a-dict", [], {"x": float("nan")}])
def test_validate_result_payload_rejects_invalid_or_nan(bad_result):
    with pytest.raises(HTTPException) as exc_info:
        _validate_result_payload(bad_result)
    assert exc_info.value.status_code == 422


def test_validate_result_payload_rejects_oversized_dict():
    oversized = {"k": "x" * _MAX_RESULT_JSON_BYTES}
    with pytest.raises(HTTPException) as exc_info:
        _validate_result_payload(oversized)
    assert exc_info.value.status_code == 422
