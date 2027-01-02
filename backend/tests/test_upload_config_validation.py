"""Unit tests for hardened input validation in backend/app/utils/upload_config.py."""

from __future__ import annotations

import pytest
from app.utils import upload_config


@pytest.mark.parametrize(
    "raw,expected",
    [
        (".PY", ".py"),
        ("  .cpp  ", ".cpp"),
        (".ps1", ".ps1"),
    ],
)
def test_normalize_extension_accepts_valid_extensions(raw, expected):
    assert upload_config.normalize_extension(raw) == expected


@pytest.mark.parametrize(
    "bad",
    [
        None,
        123,
        "",
        "   ",
        "py",
        ".",
        "..",
        "../.py",
        ".py\x00.exe",
        ".py/evil",
        ".py\\evil",
        ".p y",
        "." + "a" * 40,
    ],
)
def test_normalize_extension_rejects_malformed_inputs(bad):
    assert upload_config.normalize_extension(bad) == ""
    assert upload_config.is_extension_allowed(bad) is False
    assert upload_config.is_extension_blocked(bad) is False
    assert upload_config.get_allowed_mimes(bad) is None


def test_get_allowed_mimes_returns_defensive_copy():
    mimes = upload_config.get_allowed_mimes(".py")
    assert mimes is not None
    mimes.append("application/x-evil")
    assert "application/x-evil" not in upload_config.ALLOWED_MIME_TYPES[".py"]


@pytest.mark.parametrize("bad_size", [0, -1, True, False, "5", 5.5, 200 * 1024 * 1024])
def test_validate_max_file_size_rejects_invalid_values(bad_size):
    with pytest.raises(ValueError):
        upload_config.validate_max_file_size(bad_size)
    with pytest.raises(ValueError):
        upload_config.format_max_file_size_mb(bad_size)
    with pytest.raises(ValueError):
        upload_config.get_public_upload_config(bad_size)


@pytest.mark.parametrize("bad_precision", [-1, 7, True, "2", 1.5])
def test_format_max_file_size_mb_rejects_invalid_precision(bad_precision):
    with pytest.raises(ValueError):
        upload_config.format_max_file_size_mb(precision=bad_precision)


def test_get_upload_error_message_validates_key_and_sanitizes_detail():
    with pytest.raises(ValueError, match="Unknown upload error message key"):
        upload_config.get_upload_error_message("nonexistent_key")
    with pytest.raises(ValueError, match="detail must be a string"):
        upload_config.get_upload_error_message("invalid_mime", 123)  # type: ignore[arg-type]

    msg = upload_config.get_upload_error_message(
        "invalid_mime", " Detected:\r\napplication/pdf\x00"
    )
    assert "\r" not in msg
    assert "\n" not in msg
    assert "\x00" not in msg
    assert "application/pdf" in msg


def test_get_public_upload_config_returns_defensive_copies():
    cfg = upload_config.get_public_upload_config()
    cfg["allowed_extensions"].append(".evil")  # type: ignore[union-attr]
    cfg["blocked_extensions"].clear()  # type: ignore[union-attr]
    cfg["allowed_mime_types"][".py"].append("application/x-evil")  # type: ignore[index]

    assert ".evil" not in upload_config.ALLOWED_EXTENSIONS
    assert ".exe" in upload_config.BLOCKED_EXTENSIONS
    assert "application/x-evil" not in upload_config.ALLOWED_MIME_TYPES[".py"]
