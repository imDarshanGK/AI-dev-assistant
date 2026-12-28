"""Focused input-validation tests for the subscribe router (#1284)."""

import pytest
from app.routers.subscribe import (
    _MAX_EMAIL_LEN,
    _MAX_TOKEN_LEN,
    _validate_email,
    _validate_token,
)
from fastapi import HTTPException


def test_validate_email_normalizes_valid_address():
    assert _validate_email("  User@Example.COM  ") == "user@example.com"


@pytest.mark.parametrize(
    "bad_email",
    [None, "", "   ", "not-an-email", "missing@domain", "@example.com", "a b@c.com"],
)
def test_validate_email_rejects_missing_or_malformed(bad_email):
    with pytest.raises(HTTPException) as exc_info:
        _validate_email(bad_email)
    assert exc_info.value.status_code == 422


def test_validate_email_rejects_over_max_length():
    oversized = ("a" * _MAX_EMAIL_LEN) + "@example.com"
    with pytest.raises(HTTPException) as exc_info:
        _validate_email(oversized)
    assert exc_info.value.status_code == 422


def test_validate_token_trims_valid_token():
    assert _validate_token("  abc123  ") == "abc123"


@pytest.mark.parametrize("bad_token", [None, "", "   ", 123])
def test_validate_token_rejects_missing_or_blank(bad_token):
    with pytest.raises(HTTPException) as exc_info:
        _validate_token(bad_token)
    assert exc_info.value.status_code == 422


def test_validate_token_rejects_over_max_length():
    with pytest.raises(HTTPException) as exc_info:
        _validate_token("t" * (_MAX_TOKEN_LEN + 1))
    assert exc_info.value.status_code == 422
