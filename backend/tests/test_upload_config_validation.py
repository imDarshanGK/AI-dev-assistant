"""Unit tests for upload configuration consistency and validation helpers."""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.utils.upload_config import (  # noqa: E402
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    BLOCKED_EXTENSIONS,
    UPLOAD_ERROR_MESSAGES,
    is_allowed_mime_type,
    max_file_size,
    normalize_extension,
    validate_upload_size,
)


def test_allowed_mime_types_have_no_duplicates():
    for ext, mime_types in ALLOWED_MIME_TYPES.items():
        assert len(mime_types) == len(set(mime_types)), f"Duplicate MIME for {ext}"


def test_allowed_and_blocked_extensions_are_disjoint():
    assert set(ALLOWED_EXTENSIONS).isdisjoint(BLOCKED_EXTENSIONS)


def test_invalid_extension_message_lists_all_allowed_extensions():
    msg = UPLOAD_ERROR_MESSAGES["invalid_extension"]
    for ext in ALLOWED_EXTENSIONS:
        assert ext in msg
        assert ext in ALLOWED_MIME_TYPES


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (".PY", ".py"),
        (" .Js ", ".js"),
        (".txt", ".txt"),
    ],
)
def test_normalize_extension_accepts_valid_inputs(raw, expected):
    assert normalize_extension(raw) == expected


@pytest.mark.parametrize(
    "bad_ext",
    [None, 123, "", "   ", "py", ".", "../.py", "a/.py", "a\\.py", ".py\x00"],
)
def test_normalize_extension_rejects_malformed_inputs(bad_ext):
    with pytest.raises(ValueError, match="Unsupported file type"):
        normalize_extension(bad_ext)


def test_is_allowed_mime_type_validates_extension_and_mime():
    assert is_allowed_mime_type(".PY", " text/plain ") is True
    assert is_allowed_mime_type(".cpp", "text/x-c++src") is True
    assert is_allowed_mime_type(".py", "application/x-msdownload") is False
    assert is_allowed_mime_type(".py", "") is False
    assert is_allowed_mime_type(".py", None) is False
    assert is_allowed_mime_type(".exe", "text/plain") is False
    assert is_allowed_mime_type("py", "text/plain") is False


def test_validate_upload_size_boundaries():
    assert validate_upload_size(0) == 0
    assert validate_upload_size(max_file_size) == max_file_size

    with pytest.raises(ValueError, match="exceed"):
        validate_upload_size(max_file_size + 1)
    with pytest.raises(ValueError, match="negative"):
        validate_upload_size(-1)
    for bad in (True, False, 1.5, "100", None):
        with pytest.raises(ValueError, match="integer"):
            validate_upload_size(bad)
