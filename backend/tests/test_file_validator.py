"""Regression tests for backend/app/utils/file_validator.py."""

from __future__ import annotations

import logging
import re
from io import BytesIO

import pytest
from app.main import app
from app.utils import file_validator
from app.utils.upload_config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    BLOCKED_EXTENSIONS,
    UPLOAD_ERROR_MESSAGES,
)
from fastapi.testclient import TestClient

client = TestClient(app)


# ── Extension parsing and double-extension checks ─────────────────────────────


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("main.py", ".py"),
        ("MAIN.PY", ".py"),
        ("App.Ts", ".ts"),
        ("archive.tar.py", ".py"),
        ("src/utils/helper.js", ".js"),
        ("README", ""),
        ("", ""),
        (".py", ""),
        (".gitignore", ""),
    ],
)
def test_get_file_extension(filename: str, expected: str):
    assert file_validator.get_file_extension(filename) == expected


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("script.py", False),
        ("malware.exe", False),
        ("README", False),
        ("payload.exe.py", True),
        ("payload.EXE.py", True),
        ("dropper.sh.txt", True),
        ("nested.bat.old.js", True),
        ("archive.zip.py", False),
        ("report.v1.2.py", False),
    ],
)
def test_has_double_extension(filename: str, expected: bool):
    assert file_validator.has_double_extension(filename) is expected


@pytest.mark.parametrize("ext", ALLOWED_EXTENSIONS)
def test_validate_file_extension_accepts_allowed_extensions(ext: str):
    assert file_validator.validate_file_extension(f"sample{ext}") == ext
    assert file_validator.validate_file_extension(f"SAMPLE{ext.upper()}") == ext
    assert file_validator.validate_file_extension(f"  sample{ext}  ") == ext


@pytest.mark.parametrize(
    "filename",
    [
        "README",
        "",
        "   ",
        ".py",
        "report.pdf",
        "notes.md",
        "bad\x00.py",
        None,
        123,
    ],
)
def test_validate_file_extension_rejects_missing_or_unsupported(filename):
    with pytest.raises(
        ValueError, match=re.escape(UPLOAD_ERROR_MESSAGES["invalid_extension"])
    ):
        file_validator.validate_file_extension(filename)


@pytest.mark.parametrize(
    "filename",
    [
        "run.exe",
        "RUN.EXE",
        "install.apk",
        "invoice.scr.txt",
        "payload.EXE.py",
        *(f"bad{ext}" for ext in BLOCKED_EXTENSIONS),
    ],
)
def test_validate_file_extension_rejects_blocked_and_double_blocked(filename: str):
    with pytest.raises(
        ValueError, match=re.escape(UPLOAD_ERROR_MESSAGES["blocked_file"])
    ):
        file_validator.validate_file_extension(filename)


# ── MIME detection and validation ─────────────────────────────────────────────


def test_detect_mime_type_identifies_text_pdf_and_empty_bytes():
    assert file_validator.detect_mime_type(b"hello world\n") == "text/plain"
    assert file_validator.detect_mime_type(b"%PDF-1.4\n") == "application/pdf"
    assert "x-empty" in file_validator.detect_mime_type(b"")


def test_validate_mime_type_accepts_real_python_snippet(caplog):
    with caplog.at_level(logging.DEBUG, logger=file_validator.__name__):
        detected = file_validator.validate_mime_type(".py", b"print('ok')\n")

    assert detected in ALLOWED_MIME_TYPES[".py"]
    assert any("Detected MIME Type:" in rec.message for rec in caplog.records)


@pytest.mark.parametrize(
    ("ext", "content"),
    [
        (".py", b"%PDF-1.4\n%fake-pdf\n"),
        (".txt", b""),
    ],
)
def test_validate_mime_type_rejects_mismatched_and_empty_content(
    ext: str, content: bytes
):
    with pytest.raises(ValueError, match=UPLOAD_ERROR_MESSAGES["invalid_mime"]):
        file_validator.validate_mime_type(ext, content)


@pytest.mark.parametrize("ext", ALLOWED_EXTENSIONS)
def test_validate_mime_type_with_stubbed_detector(monkeypatch, ext: str):
    expected_mime = ALLOWED_MIME_TYPES[ext][0]
    monkeypatch.setattr(file_validator, "detect_mime_type", lambda _b: expected_mime)
    assert file_validator.validate_mime_type(ext, b"content") == expected_mime

    monkeypatch.setattr(
        file_validator, "detect_mime_type", lambda _b: "application/x-dosexec"
    )
    with pytest.raises(ValueError, match="application/x-dosexec"):
        file_validator.validate_mime_type(ext, b"MZ")


def test_validate_mime_type_rejects_unmapped_extension(monkeypatch):
    monkeypatch.setattr(file_validator, "detect_mime_type", lambda _b: "text/plain")
    with pytest.raises(
        ValueError, match=re.escape(UPLOAD_ERROR_MESSAGES["invalid_extension"])
    ):
        file_validator.validate_mime_type(".pdf", b"hello")

    with pytest.raises(
        ValueError, match=re.escape(UPLOAD_ERROR_MESSAGES["invalid_extension"])
    ):
        file_validator.validate_mime_type(None, b"hello")


@pytest.mark.parametrize("bad_content", [None, "print('hi')", 123])
def test_detect_and_validate_reject_non_bytes_content(bad_content):
    with pytest.raises(ValueError, match="File content must be bytes"):
        file_validator.detect_mime_type(bad_content)

    with pytest.raises(ValueError, match="File content must be bytes"):
        file_validator.validate_file("ok.py", bad_content)


# ── End-to-end validate_file and router integration ───────────────────────────


def test_validate_file_success_and_rejections():
    # Use a plain expression instead of a function definition so Linux libmagic
    # reports text/plain rather than text/x-script.python (not in ALLOWED_MIME_TYPES).
    mime = file_validator.validate_file("APP.PY", b"print('ok')\n")
    assert mime in ALLOWED_MIME_TYPES[".py"]

    with pytest.raises(
        ValueError, match=re.escape(UPLOAD_ERROR_MESSAGES["blocked_file"])
    ):
        file_validator.validate_file("dropper.exe.py", b"print(1)\n")

    with pytest.raises(
        ValueError, match=re.escape(UPLOAD_ERROR_MESSAGES["invalid_extension"])
    ):
        file_validator.validate_file("", b"print(1)\n")

    with pytest.raises(
        ValueError, match=re.escape(UPLOAD_ERROR_MESSAGES["invalid_mime"])
    ):
        file_validator.validate_file("fake.py", b"%PDF-1.4\n")


def test_upload_validate_route_integration_empty_and_uppercase():
    empty_resp = client.post(
        "/upload/validate",
        files={"file": ("empty.txt", BytesIO(b""), "text/plain")},
    )
    assert empty_resp.status_code == 415
    assert UPLOAD_ERROR_MESSAGES["invalid_mime"] in empty_resp.json()["detail"]

    ok_resp = client.post(
        "/upload/validate",
        files={"file": ("HELLO.PY", BytesIO(b"print('hi')\n"), "text/plain")},
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["success"] is True
    assert ok_resp.json()["filename"] == "HELLO.PY"


def test_unsupported_type_message_lists_every_allowed_extension():
    message = UPLOAD_ERROR_MESSAGES["invalid_extension"]
    listed = message.split("Allowed types: ")[1].split(", ")
    assert listed == ALLOWED_EXTENSIONS


def test_invalid_mime_message_separates_sentences(monkeypatch):
    monkeypatch.setattr(
        file_validator, "detect_mime_type", lambda _b: "application/pdf"
    )
    expected = (
        f"{UPLOAD_ERROR_MESSAGES['invalid_mime']} "
        "Detected MIME Type : application/pdf"
    )
    with pytest.raises(ValueError, match=re.escape(expected)):
        file_validator.validate_mime_type(".py", b"content")
