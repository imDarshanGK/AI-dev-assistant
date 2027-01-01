from io import BytesIO

import pytest
from app.main import app
from app.utils.upload_config import (
    build_size_limit_error,
    format_file_size,
    max_file_size,
)
from fastapi.testclient import TestClient

client = TestClient(app)


# -----------------------------
# Allowed Files
# -----------------------------

ALLOWED_FILES = [
    ("test.py", b"print('hello')", "text/x-python"),
    ("test.js", b"console.log('hello')", "application/javascript"),
    ("test.ts", b"const x: number = 10;", "application/typescript"),
    ("test.java", b"class Main {}", "text/x-java-source"),
    ("test.cpp", b"#include <iostream>", "text/x-c++src"),
    ("test.txt", b"hello world", "text/plain"),
]


# -----------------------------
# Blocked Files
# -----------------------------

BLOCKED_FILES = [
    ("virus.exe", b"malware"),
    ("script.bat", b"echo hacked"),
    ("shell.sh", b"rm -rf /"),
    ("powershell.ps1", b"Write-Host hacked"),
    ("payload.dll", b"binarydata"),
    ("installer.msi", b"installer"),
]


# =========================================================
# TEST VALID FILES
# =========================================================


@pytest.mark.parametrize("filename,content,mime_type", ALLOWED_FILES)
def test_upload_allowed_files(filename, content, mime_type):

    response = client.post(
        "/upload/validate", files={"file": (filename, BytesIO(content), mime_type)}
    )

    assert response.status_code == 200

    data = response.json()

    assert data["success"] is True
    assert data["filename"] == filename


# =========================================================
# TEST BLOCKED EXTENSIONS
# =========================================================


@pytest.mark.parametrize("filename,content", BLOCKED_FILES)
def test_upload_blocked_files(filename, content):

    response = client.post(
        "/upload/validate",
        files={"file": (filename, BytesIO(content), "application/octet-stream")},
    )

    assert response.status_code == 415

    data = response.json()

    assert "Executable files are not allowed" in data["detail"]


# =========================================================
# TEST INVALID MIME TYPE
# =========================================================


def test_invalid_mime_type():

    response = client.post(
        "/upload/validate",
        files={
            "file": (
                "test.py",
                BytesIO(b"%PDF-1.4 fake pdf content"),
                "application/pdf",
            )
        },
    )
    print(response.json())

    assert response.status_code == 415

    data = response.json()

    assert "Invalid MIME type" in data["detail"]


# =========================================================
# TEST DOUBLE EXTENSION
# =========================================================


def test_double_extension():

    response = client.post(
        "/upload/validate",
        files={
            "file": ("virus.exe.py", BytesIO(b"print('infected')"), "text/x-python")
        },
    )

    assert response.status_code == 415

    data = response.json()

    assert "Executable files are not allowed" in data["detail"]


# =========================================================
# TEST NO FILE
# =========================================================


def test_no_file_uploaded():

    response = client.post("/upload/validate")

    assert response.status_code in [400, 422]


# =========================================================
# TEST LARGE FILE
# =========================================================


def test_large_file():

    large_content = b"a" * (6 * 1024 * 1024)

    response = client.post(
        "/upload/validate",
        files={"file": ("large.txt", BytesIO(large_content), "text/plain")},
    )

    assert response.status_code == 413
    detail = response.json()["detail"]
    assert detail == build_size_limit_error(
        "File exceeds size limit",
        len(large_content),
        max_file_size,
    )
    assert "6 MB" in detail
    assert "5 MB" in detail
    assert "Traceback" not in detail


def test_file_one_byte_over_limit_shows_distinct_sizes():
    oversized_length = max_file_size + 1
    large_content = b"a" * oversized_length

    response = client.post(
        "/upload/validate",
        files={"file": ("slightly-large.txt", BytesIO(large_content), "text/plain")},
    )

    assert response.status_code == 413
    detail = response.json()["detail"]
    assert f"{oversized_length:,} bytes" in detail
    assert "max 5 MB" in detail
    assert "5.00 MB" not in detail


@pytest.mark.parametrize(
    "size_bytes,expected",
    [
        (0, "0 B"),
        (512, "512 B"),
        (1024, "1 KB"),
        (1536, "1.50 KB"),
        (5 * 1024 * 1024, "5 MB"),
        (10 * 1024 * 1024, "10 MB"),
    ],
)
def test_format_file_size(size_bytes, expected):
    assert format_file_size(size_bytes) == expected


# ========================================================
# TEST UPLOAD INFO ENDPOINT
# =========================================================


def test_upload_info():
    response = client.get("/upload/")

    assert response.status_code == 200

    data = response.json()

    assert "max_file_size_MB" in data
    assert "blocked_extensions" in data
    assert "allowed_extensions" in data
    assert "allowed_mime_types" in data


# ========================================================
# TEST SUCCESSFUL UPLOAD RESPONSE
# =========================================================


def test_successful_upload_response():
    filename = "test.txt"
    content = b"hello world"
    mime_type = "text/plain"

    response = client.post(
        "/upload/validate",
        files={"file": (filename, BytesIO(content), mime_type)},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["content_type"] == mime_type
    assert "size" in data


# ========================================================
# TEST MAXIMUM FILE SIZE ALLOWED
# =========================================================


def test_max_file_size_allowed():
    large_content = b"a" * (5 * 1024 * 1024)

    response = client.post(
        "/upload/validate",
        files={
            "file": (
                "large.txt",
                BytesIO(large_content),
                "text/plain",
            )
        },
    )

    assert response.status_code == 200


def test_upload_exact_response_size() -> None:
    """Verify the formatted upload size."""
    response = client.post(
        "/upload/validate",
        files={"file": ("notes.txt", BytesIO(b"a" * 1024), "text/plain")},
    )

    assert response.status_code == 200
    assert response.json()["size"] == "1.00 KB"


@pytest.mark.parametrize("filename", ["notes.csv", "README"])
def test_upload_unsupported_extension(filename: str) -> None:
    """Reject unsupported file extensions."""
    response = client.post(
        "/upload/validate",
        files={"file": (filename, BytesIO(b"hello world"), "text/plain")},
    )

    assert response.status_code == 415
    assert "Unsupported file type" in response.json()["detail"]


def test_upload_uppercase_extension() -> None:
    """Accept uppercase supported extensions."""
    response = client.post(
        "/upload/validate",
        files={"file": ("NOTES.TXT", BytesIO(b"hello world"), "text/plain")},
    )

    assert response.status_code == 200
    assert response.json()["filename"] == "NOTES.TXT"
