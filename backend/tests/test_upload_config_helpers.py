"""Unit tests for shared helpers and deduplicated config in upload_config.py."""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.utils import upload_config  # noqa: E402


def test_allowed_mime_types_has_no_duplicate_entries():
    assert upload_config.ALLOWED_EXTENSIONS == list(
        upload_config.ALLOWED_MIME_TYPES.keys()
    )
    for ext, mimes in upload_config.ALLOWED_MIME_TYPES.items():
        assert len(mimes) == len(set(mimes)), f"Duplicate MIME entries for {ext}"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (".PY", ".py"),
        ("  .Ts  ", ".ts"),
        (None, ""),
        (123, ""),
        ("   ", ""),
    ],
)
def test_normalize_extension(raw, expected):
    assert upload_config.normalize_extension(raw) == expected


def test_extension_and_mime_lookup_helpers():
    assert upload_config.is_extension_allowed(" .PY ") is True
    assert upload_config.is_extension_allowed(".pdf") is False
    assert upload_config.is_extension_allowed(None) is False

    assert upload_config.is_extension_blocked(" .EXE ") is True
    assert upload_config.is_extension_blocked(".py") is False
    assert upload_config.is_extension_blocked(None) is False

    assert (
        upload_config.get_allowed_mimes(" .CPP ")
        == upload_config.ALLOWED_MIME_TYPES[".cpp"]
    )
    assert upload_config.get_allowed_mimes(".pdf") is None
    assert upload_config.get_allowed_mimes("") is None
    assert upload_config.get_allowed_mimes(None) is None


def test_formatting_error_and_public_config_helpers():
    assert upload_config.format_max_file_size_mb(5 * 1024 * 1024) == "5.00 MB"
    assert (
        upload_config.format_max_file_size_mb(5 * 1024 * 1024, precision=None)
        == "5.0 MB"
    )
    assert (
        upload_config.get_upload_error_message("invalid_mime", detail=" Detected: x")
        == "Invalid MIME type detected. Detected: x"
    )

    payload = upload_config.get_public_upload_config()
    assert payload["max_file_size_MB"] == "5.00 MB"
    assert payload["allowed_extensions"] == upload_config.ALLOWED_EXTENSIONS
    assert payload["blocked_extensions"] == upload_config.BLOCKED_EXTENSIONS
    assert payload["allowed_mime_types"] == upload_config.ALLOWED_MIME_TYPES
