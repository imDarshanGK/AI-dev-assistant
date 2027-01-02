import re

_BYTES_PER_MB = 1024 * 1024
_MAX_CONFIGURABLE_FILE_SIZE = 100 * _BYTES_PER_MB
_MAX_PRECISION = 6
_VALID_EXTENSION_RE = re.compile(r"^\.[a-z0-9]{1,31}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_COMMON_SOURCE_MIMES = ("text/plain", "application/octet-stream")


def _unique_mimes(*mimes: str) -> list[str]:
    """Return MIME types in order without duplicates."""
    return list(dict.fromkeys(mimes))


ALLOWED_MIME_TYPES = {
    ".py": _unique_mimes(
        "text/x-python",
        "application/x-python-code",
        *_COMMON_SOURCE_MIMES,
    ),
    ".js": _unique_mimes(
        "application/javascript",
        "text/javascript",
        "text/plain",
    ),
    ".ts": _unique_mimes(
        "application/typescript",
        "text/typescript",
        "application/x-typescript",
        "video/mp2t",
        "text/plain",
    ),
    ".java": _unique_mimes(
        "text/x-java-source",
        "text/java",
        "application/java",
        *_COMMON_SOURCE_MIMES,
    ),
    ".cpp": _unique_mimes(
        "text/x-c++src",
        "text/x-c",
        "application/x-c++",
        "text/x-csrc",
        "application/x-cplusplus",
        *_COMMON_SOURCE_MIMES,
    ),
    ".txt": [
        "text/plain",
    ],
}

ALLOWED_EXTENSIONS = list(ALLOWED_MIME_TYPES.keys())

BLOCKED_EXTENSIONS = [
    ".exe",
    ".bat",
    ".cmd",
    ".sh",
    ".ps1",
    ".dll",
    ".scr",
    ".msi",
    ".apk",
]

max_file_size = 5 * _BYTES_PER_MB  # 5 MB

UPLOAD_ERROR_MESSAGES = {
    "invalid_extension": (
        f"Unsupported file type. Allowed types: {', '.join(ALLOWED_EXTENSIONS)}"
    ),
    "blocked_file": "Executable files are not allowed.",
    "invalid_mime": "Invalid MIME type detected.",
}


def validate_max_file_size(size_bytes: object) -> int:
    """Validate that a file size limit is a positive integer within safe bounds."""
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int):
        raise ValueError("size_bytes must be a positive integer.")
    if size_bytes <= 0 or size_bytes > _MAX_CONFIGURABLE_FILE_SIZE:
        raise ValueError(
            f"size_bytes must be between 1 and {_MAX_CONFIGURABLE_FILE_SIZE} bytes."
        )
    return size_bytes


def normalize_extension(ext: object) -> str:
    """Normalize and validate an extension string for safe case-insensitive lookups."""
    if not isinstance(ext, str):
        return ""
    cleaned = ext.strip().lower()
    if not cleaned or not _VALID_EXTENSION_RE.fullmatch(cleaned):
        return ""
    return cleaned


def get_allowed_mimes(ext: object) -> list[str] | None:
    """Return a copy of allowed MIME types for ``ext`` (normalized), or ``None``."""
    normalized = normalize_extension(ext)
    if not normalized:
        return None
    mimes = ALLOWED_MIME_TYPES.get(normalized)
    return list(mimes) if mimes is not None else None


def is_extension_allowed(ext: object) -> bool:
    """Return True when ``ext`` is in ``ALLOWED_EXTENSIONS``."""
    return normalize_extension(ext) in ALLOWED_EXTENSIONS


def is_extension_blocked(ext: object) -> bool:
    """Return True when ``ext`` is in ``BLOCKED_EXTENSIONS``."""
    return normalize_extension(ext) in BLOCKED_EXTENSIONS


def format_max_file_size_mb(
    size_bytes: int = max_file_size,
    *,
    precision: int | None = 2,
) -> str:
    """Format a validated byte limit as a human-readable megabyte string."""
    validated_size = validate_max_file_size(size_bytes)
    if precision is not None:
        if (
            isinstance(precision, bool)
            or not isinstance(precision, int)
            or not (0 <= precision <= _MAX_PRECISION)
        ):
            raise ValueError(
                f"precision must be None or an integer between 0 and {_MAX_PRECISION}."
            )
    size_mb = validated_size / _BYTES_PER_MB
    if precision is None:
        return f"{size_mb} MB"
    return f"{size_mb:.{precision}f} MB"


def get_upload_error_message(message_key: str, detail: str = "") -> str:
    """Format a validated upload error message from ``UPLOAD_ERROR_MESSAGES``."""
    if not isinstance(message_key, str) or message_key not in UPLOAD_ERROR_MESSAGES:
        raise ValueError(f"Unknown upload error message key: {message_key!r}")
    if not isinstance(detail, str):
        raise ValueError("detail must be a string.")
    safe_detail = _CONTROL_CHARS_RE.sub("", detail)
    return f"{UPLOAD_ERROR_MESSAGES[message_key]}{safe_detail}"


def get_public_upload_config(size_limit: int = max_file_size) -> dict[str, object]:
    """Build a defensive copy of the public upload configuration response."""
    validated_limit = validate_max_file_size(size_limit)
    return {
        "max_file_size_MB": format_max_file_size_mb(validated_limit),
        "blocked_extensions": list(BLOCKED_EXTENSIONS),
        "allowed_extensions": list(ALLOWED_EXTENSIONS),
        "allowed_mime_types": {k: list(v) for k, v in ALLOWED_MIME_TYPES.items()},
    }
