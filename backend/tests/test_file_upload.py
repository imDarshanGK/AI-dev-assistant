from io import BytesIO
from unittest.mock import patch

import magic
import pytest
from app.main import app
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
    assert response.status_code == 415
    assert response.json() == {"detail": "Invalid MIME type detected."}


@pytest.mark.parametrize("filename", ["README", "notes.csv"])
def test_unsupported_extension_lists_allowed_types(filename: str) -> None:
    """Rejection guidance should agree with the upload discovery endpoint."""
    extensions = client.get("/upload/").json()["allowed_extensions"]
    response = client.post("/upload/validate", files={"file": (filename, b"text")})

    assert response.status_code == 415
    assert response.json() == {
        "detail": "Unsupported file type. Allowed types: " + ", ".join(extensions)
    }


def test_mime_detection_unavailable() -> None:
    """A detector failure is a service error, not a rejected file."""
    with patch(
        "app.utils.file_validator.detect_mime_type",
        side_effect=magic.MagicException("internal detector detail"),
    ):
        response = client.post(
            "/upload/validate", files={"file": ("notes.txt", b"text")}
        )

    assert response.status_code == 503
    assert response.json() == {"detail": "File type detection is unavailable."}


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
