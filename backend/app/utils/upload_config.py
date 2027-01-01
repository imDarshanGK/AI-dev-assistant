_BYTES_PER_MB = 1024 * 1024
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


def format_file_size(size_bytes: int) -> str:
    """Format a byte count into a human-readable unit string."""
    clamped = max(int(size_bytes), 0)
    if clamped < 1024:
        return f"{clamped} B"

    value = float(clamped)
    for unit in ("KB", "MB", "GB"):
        value /= 1024.0
        if value < 1024 or unit == "GB":
            if value.is_integer():
                return f"{int(value)} {unit}"
            return f"{value:.2f} {unit}"

    return f"{clamped} B"


def _format_observed_size(observed_bytes: int, limit_bytes: int) -> str:
    """Format an observed size so values just over the limit stay distinct."""
    observed = max(int(observed_bytes), 0)
    limit = max(int(limit_bytes), 0)
    formatted_observed = format_file_size(observed)
    formatted_limit = format_file_size(limit)
    if observed > limit and (
        formatted_observed == formatted_limit
        or formatted_observed.replace(".00 ", " ") == formatted_limit
    ):
        return f"{observed:,} bytes"
    return formatted_observed


def build_size_limit_error(
    label: str,
    observed_bytes: int,
    limit_bytes: int,
    *,
    is_lower_bound: bool = False,
) -> str:
    """Build a UI-safe error message with observed and maximum file sizes."""
    limit_text = format_file_size(limit_bytes)
    observed_text = _format_observed_size(observed_bytes, limit_bytes)
    observed_phrase = f"at least {observed_text}" if is_lower_bound else observed_text
    return f"{label} ({observed_phrase}; max {limit_text})."


UPLOAD_ERROR_MESSAGES = {
    "invalid_extension": (
        f"Unsupported file type. Allowed types: {', '.join(ALLOWED_EXTENSIONS)}"
    ),
    "blocked_file": "Executable files are not allowed.",
    "invalid_mime": "Invalid MIME type detected.",
}


def normalize_extension(ext: object) -> str:
    """Normalize an extension string for consistent case-insensitive lookups."""
    if not isinstance(ext, str):
        return ""
    return ext.strip().lower()


def get_allowed_mimes(ext: object) -> list[str] | None:
    """Return allowed MIME types for ``ext`` (normalized), or ``None`` if unmapped."""
    normalized = normalize_extension(ext)
    if not normalized:
        return None
    return ALLOWED_MIME_TYPES.get(normalized)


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
    """Format a byte limit as a human-readable megabyte string."""
    size_mb = size_bytes / _BYTES_PER_MB
    if precision is None:
        return f"{size_mb} MB"
    return f"{size_mb:.{precision}f} MB"


def get_upload_error_message(message_key: str, detail: str = "") -> str:
    """Format an upload validation error message from ``UPLOAD_ERROR_MESSAGES``."""
    return f"{UPLOAD_ERROR_MESSAGES[message_key]}{detail}"


def get_public_upload_config(size_limit: int = max_file_size) -> dict[str, object]:
    """Build the public upload configuration response dictionary."""
    return {
        "max_file_size_MB": format_max_file_size_mb(size_limit),
        "blocked_extensions": BLOCKED_EXTENSIONS,
        "allowed_extensions": ALLOWED_EXTENSIONS,
        "allowed_mime_types": ALLOWED_MIME_TYPES,
    }
