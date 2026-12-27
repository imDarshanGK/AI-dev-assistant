import logging
from pathlib import Path

import magic

from .upload_config import (
    ALLOWED_EXTENSIONS,
    ALLOWED_MIME_TYPES,
    BLOCKED_EXTENSIONS,
    UPLOAD_ERROR_MESSAGES,
)

logger = logging.getLogger(__name__)


def _clean_filename(filename: str) -> str:
    """Validate string filename inputs before inspecting suffixes."""
    if not isinstance(filename, str) or "\x00" in filename:
        raise ValueError(UPLOAD_ERROR_MESSAGES["invalid_extension"])
    return filename.strip()


def _validate_content_bytes(file_content: bytes) -> bytes:
    """Ensure uploaded content is bytes-like before MIME detection."""
    if not isinstance(file_content, (bytes, bytearray)):
        raise ValueError("File content must be bytes.")
    return bytes(file_content)


def get_file_extension(filename: str) -> str:
    """Return the lowercased file extension for a validated filename."""
    cleaned = _clean_filename(filename)
    return Path(cleaned).suffix.lower()


def has_double_extension(filename: str) -> bool:
    """Return True when an earlier filename suffix is a blocked extension."""
    cleaned = _clean_filename(filename)
    suffixes = Path(cleaned).suffixes

    if len(suffixes) <= 1:
        return False

    return any(ext.lower() in BLOCKED_EXTENSIONS for ext in suffixes[:-1])


def validate_file_extension(filename: str) -> str:
    """Validate filename extension against blocked and allowed lists."""
    extension = get_file_extension(filename)

    if not extension:
        raise ValueError(UPLOAD_ERROR_MESSAGES["invalid_extension"])

    if has_double_extension(filename):
        raise ValueError(UPLOAD_ERROR_MESSAGES["blocked_file"])

    if extension in BLOCKED_EXTENSIONS:
        raise ValueError(UPLOAD_ERROR_MESSAGES["blocked_file"])

    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError(UPLOAD_ERROR_MESSAGES["invalid_extension"])
    return extension


def detect_mime_type(file_content: bytes) -> str:
    """Detect the MIME type of uploaded bytes using libmagic."""
    payload = _validate_content_bytes(file_content)
    mime = magic.Magic(mime=True)
    return mime.from_buffer(payload)


def validate_mime_type(ext: str, filecontent: bytes) -> str:
    """Verify the detected MIME type is permitted for ``ext``."""
    if not isinstance(ext, str):
        raise ValueError(UPLOAD_ERROR_MESSAGES["invalid_extension"])
    allowed_mimes = ALLOWED_MIME_TYPES.get(ext.strip().lower())
    if not allowed_mimes:
        raise ValueError(UPLOAD_ERROR_MESSAGES["invalid_extension"])

    detected_mime = detect_mime_type(filecontent)
    logger.debug("Detected MIME Type: %s", detected_mime)
    if detected_mime not in allowed_mimes:
        raise ValueError(
            f"{UPLOAD_ERROR_MESSAGES['invalid_mime']} "
            f"Detected MIME Type : {detected_mime}"
        )
    return detected_mime


def validate_file(filename: str, filecontent: bytes) -> str:
    """Validate filename extension and byte-level MIME type."""
    ext = validate_file_extension(filename)
    return validate_mime_type(ext=ext, filecontent=filecontent)
