"""Error-handling tests for the upload file validation router."""

from __future__ import annotations

import logging
import os
import sys
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import UploadFile

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import main as app_main
from app.routers import upload_file as upload_router
from app.utils import file_validator

client = TestClient(app_main.app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _clear_rate_limiter():
    app_main._request_counts.clear()
    yield
    app_main._request_counts.clear()


@pytest.mark.parametrize("exc_cls", [OSError, RuntimeError, ValueError])
def test_upload_stream_read_error_returns_400_without_leaking_details(
    monkeypatch, caplog, exc_cls
):
    async def _broken_read(self, _size: int = -1):
        raise exc_cls("INTERNAL_STREAM_PATH /tmp/upload_secret")

    monkeypatch.setattr(UploadFile, "read", _broken_read)

    with caplog.at_level(logging.ERROR, logger="app.routers.upload_file"):
        res = client.post(
            "/upload/validate",
            files={"file": ("sample.py", BytesIO(b"print(1)"), "text/x-python")},
        )

    assert res.status_code == 400
    assert res.json() == {"detail": "Failed to read uploaded file."}
    assert "INTERNAL_STREAM_PATH" not in res.text
    assert "INTERNAL_STREAM_PATH" not in caplog.text
    assert any(
        f"upload_stream_read_failed error_type={exc_cls.__name__}" in r.message
        for r in caplog.records
    )


def test_upload_non_bytes_payload_returns_400(monkeypatch, caplog):
    async def _bad_payload_read(self, _size: int = -1):
        return None

    monkeypatch.setattr(UploadFile, "read", _bad_payload_read)

    with caplog.at_level(logging.ERROR, logger="app.routers.upload_file"):
        res = client.post(
            "/upload/validate",
            files={"file": ("sample.py", BytesIO(b"print(1)"), "text/x-python")},
        )

    assert res.status_code == 400
    assert res.json() == {"detail": "Failed to read uploaded file."}
    assert any(
        "upload_stream_invalid_payload payload_type=NoneType" in r.message
        for r in caplog.records
    )


def test_upload_unexpected_validator_failure_returns_clean_500(monkeypatch, caplog):
    def _broken_validator(*, filename: str, filecontent: bytes):
        raise OSError("LIBMAGIC_SECRET_DB_PATH /etc/magic.mgc")

    monkeypatch.setattr(upload_router, "validate_file", _broken_validator)

    with caplog.at_level(logging.ERROR, logger="app.routers.upload_file"):
        res = client.post(
            "/upload/validate",
            files={"file": ("sample.py", BytesIO(b"print(1)"), "text/x-python")},
        )

    assert res.status_code == 500
    assert res.json() == {"detail": "Unable to validate uploaded file."}
    assert "LIBMAGIC_SECRET_DB_PATH" not in res.text
    assert "LIBMAGIC_SECRET_DB_PATH" not in caplog.text
    assert any(
        "upload_validation_failed error_type=OSError" in r.message
        for r in caplog.records
    )


def test_upload_value_error_still_returns_415_and_logs_warning(monkeypatch, caplog):
    def _reject_validator(*, filename: str, filecontent: bytes):
        raise ValueError("Invalid MIME type")

    monkeypatch.setattr(upload_router, "validate_file", _reject_validator)

    with caplog.at_level(logging.WARNING, logger="app.routers.upload_file"):
        res = client.post(
            "/upload/validate",
            files={"file": ("sample.py", BytesIO(b"print(1)"), "text/x-python")},
        )

    assert res.status_code == 415
    assert res.json() == {"detail": "Invalid MIME type"}
    assert any(
        "upload_validation_rejected error_type=ValueError" in r.message
        for r in caplog.records
    )


def test_upload_magic_exception_from_real_validator_returns_clean_500(
    monkeypatch, caplog
):
    def _broken_magic(*_args, **_kwargs):
        raise file_validator.magic.MagicException("SECRET_MAGIC_DB_DETAIL")

    monkeypatch.setattr(file_validator.magic, "Magic", _broken_magic)

    with caplog.at_level(logging.ERROR, logger="app.routers.upload_file"):
        res = client.post(
            "/upload/validate",
            files={"file": ("sample.py", BytesIO(b"print(1)"), "text/x-python")},
        )

    assert res.status_code == 500
    assert res.json() == {"detail": "Unable to validate uploaded file."}
    assert "SECRET_MAGIC_DB_DETAIL" not in res.text
    assert "SECRET_MAGIC_DB_DETAIL" not in caplog.text
    assert any(
        "upload_validation_failed error_type=MagicException" in r.message
        for r in caplog.records
    )


@pytest.mark.parametrize(
    "size,expected_status",
    [
        (1023, 200),
        (1024, 200),
        (1025, 413),
    ],
)
def test_upload_read_respects_size_limit(
    monkeypatch: pytest.MonkeyPatch,
    size: int,
    expected_status: int,
) -> None:
    """Verify bounded reads and exact upload size boundaries."""
    monkeypatch.setattr(upload_router, "max_file_size", 1024)
    original_read = UploadFile.read
    read_sizes = []

    async def tracked_read(self, size: int = -1) -> bytes:
        read_sizes.append(size)
        return await original_read(self, size)

    monkeypatch.setattr(UploadFile, "read", tracked_read)

    response = client.post(
        "/upload/validate",
        files={"file": ("sample.txt", b"a" * size, "text/plain")},
    )

    assert response.status_code == expected_status
    assert read_sizes == [1025]
