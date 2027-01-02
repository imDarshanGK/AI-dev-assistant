"""Tests for upload configuration observability."""

import logging

import pytest
from app import observability
from app.main import app
from app.utils import file_validator
from fastapi.testclient import TestClient

client = TestClient(app)


def _counter_value(operation, outcome):
    return observability.UPLOAD_CONFIG_OPERATIONS_TOTAL.labels(
        operation=operation, outcome=outcome
    )._value.get()


def _duration_count(operation, outcome):
    for metric in observability.UPLOAD_CONFIG_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name.endswith("_count")
                and sample.labels.get("operation") == operation
                and sample.labels.get("outcome") == outcome
            ):
                return sample.value
    return 0.0


def test_config_read_observability(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = _counter_value("config_read", "success")
    duration = _duration_count("config_read", "success")

    response = client.get("/upload/")

    assert response.status_code == 200
    assert "allowed_extensions" in response.json()
    assert _counter_value("config_read", "success") == before + 1
    assert _duration_count("config_read", "success") == duration + 1


@pytest.mark.parametrize(
    "filename, content, status, operation, outcome",
    [
        ("notes.txt", b"hello world", 200, "mime_check", "success"),
        ("notes.pdf", b"hello world", 415, "extension_check", "invalid_extension"),
        ("notes.exe", b"hello world", 415, "extension_check", "blocked_extension"),
        ("notes.EXE.py", b"hello world", 415, "extension_check", "blocked_extension"),
        ("notes.txt", b"%PDF-1.4\n", 415, "mime_check", "invalid_mime"),
        (
            "notes.txt",
            b"a" * (5 * 1024 * 1024 + 1),
            413,
            "size_check",
            "oversized",
        ),
    ],
)
def test_upload_outcomes(monkeypatch, filename, content, status, operation, outcome):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = _counter_value(operation, outcome)
    duration = _duration_count(operation, outcome)

    response = client.post(
        "/upload/validate",
        files={"file": (filename, content, "text/plain")},
    )

    assert response.status_code == status
    assert _counter_value(operation, outcome) == before + 1
    assert _duration_count(operation, outcome) == duration + 1


def test_successful_upload_records_all_validation_steps(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    operations = ("upload_read", "size_check", "extension_check", "mime_check")
    before = {
        operation: _counter_value(operation, "success") for operation in operations
    }

    response = client.post(
        "/upload/validate",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )

    assert response.status_code == 200

    for operation in operations:
        assert _counter_value(operation, "success") == before[operation] + 1


def test_oversized_upload_skips_extension_and_mime_checks(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    extension_before = _counter_value("extension_check", "success")
    mime_before = _counter_value("mime_check", "success")

    response = client.post(
        "/upload/validate",
        files={
            "file": (
                "notes.txt",
                b"a" * (5 * 1024 * 1024 + 1),
                "text/plain",
            )
        },
    )

    assert response.status_code == 413
    assert _counter_value("extension_check", "success") == extension_before
    assert _counter_value("mime_check", "success") == mime_before


def test_metrics_disabled(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    before = _counter_value("extension_check", "success")
    duration = _duration_count("extension_check", "success")

    assert file_validator.validate_file_extension("notes.txt") == ".txt"

    assert _counter_value("extension_check", "success") == before
    assert _duration_count("extension_check", "success") == duration


def test_unexpected_error_is_recorded_and_propagated(monkeypatch, caplog):
    monkeypatch.setenv("METRICS_ENABLED", "true")

    def fail(_content):
        raise RuntimeError("private-error-details")

    monkeypatch.setattr(file_validator, "detect_mime_type", fail)
    before = _counter_value("mime_check", "error")
    duration = _duration_count("mime_check", "error")

    with caplog.at_level(logging.WARNING, logger=file_validator.__name__):
        with pytest.raises(RuntimeError, match="private-error-details"):
            file_validator.validate_file("notes.txt", b"hello")

    assert _counter_value("mime_check", "error") == before + 1
    assert _duration_count("mime_check", "error") == duration + 1
    assert "outcome=error" in caplog.text
    assert "private-error-details" not in caplog.text


def test_upload_logs_do_not_expose_filename_or_content(caplog):
    with caplog.at_level(logging.DEBUG, logger="app"):
        response = client.post(
            "/upload/validate",
            files={
                "file": (
                    "private-filename.txt",
                    b"private-file-content",
                    "text/plain",
                )
            },
        )

    assert response.status_code == 200
    assert "event=upload_config_operation" in caplog.text
    assert "private-filename.txt" not in caplog.text
    assert "private-file-content" not in caplog.text


def test_metrics_exposition(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    client.get("/upload/")
    payload, _ = observability.render_metrics()

    assert b"qyverixai_upload_config_operations_total" in payload
    assert b"qyverixai_upload_config_operation_duration_seconds" in payload
