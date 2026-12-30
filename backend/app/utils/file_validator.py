import logging
import time
from contextlib import contextmanager
from pathlib import Path

import magic

from ..observability import (
    FILE_VALIDATOR_OPERATION_DURATION_SECONDS,
    FILE_VALIDATOR_OPERATIONS_TOTAL,
    metrics_enabled,
    observe_upload_config_operation,
)
from .upload_config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    BLOCKED_EXTENSIONS,
    UPLOAD_ERROR_MESSAGES,
)

logger = logging.getLogger(__name__)


@contextmanager
def _observe_validator_operation(operation: str):
    """Record count, duration metrics, and safe logs for a validator operation."""
    started = time.perf_counter()
    outcome = "success"
    try:
        yield
    except ValueError:
        outcome = "rejected"
        raise
    except Exception as exc:
        outcome = "error"
        logger.error(
            "file_validator_failed operation=%s error_type=%s duration_ms=%.2f",
            operation,
            type(exc).__name__,
            (time.perf_counter() - started) * 1000,
        )
        raise
    finally:
        elapsed = time.perf_counter() - started
        duration_ms = elapsed * 1000
        if outcome == "success":
            logger.debug(
                "file_validator_completed operation=%s duration_ms=%.2f",
                operation,
                duration_ms,
            )
        elif outcome == "rejected":
            logger.warning(
                "file_validator_rejected operation=%s duration_ms=%.2f",
                operation,
                duration_ms,
            )
        if metrics_enabled():
            FILE_VALIDATOR_OPERATIONS_TOTAL.labels(
                operation=operation, outcome=outcome
            ).inc()
            FILE_VALIDATOR_OPERATION_DURATION_SECONDS.labels(
                operation=operation
            ).observe(elapsed)


def _raise_upload_error(message_key: str, detail: str = "") -> None:
    """Raise a ``ValueError`` using a shared upload error message."""
    raise ValueError(f"{UPLOAD_ERROR_MESSAGES[message_key]}{detail}")


def _clean_filename(filename: str) -> str:
    """Validate string filename inputs before inspecting suffixes."""
    if not isinstance(filename, str) or "\x00" in filename:
        _raise_upload_error("invalid_extension")
    return filename.strip()


def _filename_suffixes(filename: str) -> list[str]:
    """Return the lowercased suffixes of a validated filename."""
    return [suffix.lower() for suffix in Path(_clean_filename(filename)).suffixes]


def _validate_content_bytes(file_content: bytes) -> bytes:
    """Ensure uploaded content is bytes-like before MIME detection."""
    if not isinstance(file_content, (bytes, bytearray)):
        raise ValueError("File content must be bytes.")
    return bytes(file_content)


def get_file_extension(filename: str) -> str:
    """Return the lowercased file extension for a validated filename."""
    suffixes = _filename_suffixes(filename)
    return suffixes[-1] if suffixes else ""


def has_double_extension(filename: str) -> bool:
    """Return True when an earlier filename suffix is a blocked extension."""
    suffixes = _filename_suffixes(filename)
    return len(suffixes) > 1 and any(
        extension in BLOCKED_EXTENSIONS for extension in suffixes[:-1]
    )


def validate_file_extension(filename: str) -> str:
    """Validate filename extension against blocked and allowed lists."""
    with observe_upload_config_operation("extension_check", logger) as reject:
        try:
            extension = get_file_extension(filename)
        except ValueError:
            reject("invalid_extension")
            raise

        if not extension:
            reject("invalid_extension")
            _raise_upload_error("invalid_extension")

        if extension in BLOCKED_EXTENSIONS or has_double_extension(filename):
            reject("blocked_extension")
            _raise_upload_error("blocked_file")

        if extension not in ALLOWED_EXTENSIONS:
            reject("invalid_extension")
            _raise_upload_error("invalid_extension")

        return extension


def detect_mime_type(file_content: bytes) -> str:
    """Detect the MIME type of uploaded bytes using libmagic."""
    with _observe_validator_operation("detect_mime_type"):
        payload = _validate_content_bytes(file_content)
        mime = magic.Magic(mime=True)
        return mime.from_buffer(payload)


def validate_mime_type(ext: str, filecontent: bytes) -> str:
    """Verify the detected MIME type is permitted for ``ext``."""
    with observe_upload_config_operation("mime_check", logger) as reject:
        allowed_mimes = (
            ALLOWED_MIME_TYPES.get(ext.strip().lower())
            if isinstance(ext, str)
            else None
        )

        if not allowed_mimes:
            reject("invalid_extension")
            _raise_upload_error("invalid_extension")

        try:
            detected_mime = detect_mime_type(filecontent)
        except ValueError:
            if not isinstance(filecontent, (bytes, bytearray)):
                reject("invalid_content")
            raise

        logger.debug(
            "Detected MIME Type: %s",
            detected_mime if detected_mime in allowed_mimes else "unapproved",
        )

        if detected_mime not in allowed_mimes:
            reject("invalid_mime")
            _raise_upload_error(
                "invalid_mime", detail=f" Detected MIME Type : {detected_mime}"
            )

        return detected_mime


def validate_file(filename: str, filecontent: bytes) -> str:
    """Validate filename extension and byte-level MIME type."""
    with _observe_validator_operation("validate_file"):
        ext = validate_file_extension(filename)
        return validate_mime_type(ext=ext, filecontent=filecontent)
