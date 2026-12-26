ALLOWED_EXTENSIONS = [".py", ".js", ".ts", ".java", ".cpp", ".txt"]

ALLOWED_MIME_TYPES = {
    ".py": [
        "text/x-python",
        "application/x-python-code",
        "text/plain",
        "application/octet-stream",
    ],
    ".js": [
        "application/javascript",
        "text/javascript",
        "text/plain",
    ],
    ".ts": [
        "application/typescript",
        "text/typescript",
        "application/x-typescript",
        "video/mp2t",
        "text/plain",
    ],
    ".java": [
        "text/x-java-source",
        "text/java",
        "application/java",
        "text/plain",
        "application/octet-stream",
    ],
    ".cpp": [
        "text/x-c++src",
        "text/x-c",
        "application/x-c++",
        "text/x-csrc",
        "application/x-cplusplus",
        "text/plain",
        "application/octet-stream",
    ],
    ".txt": [
        "text/plain",
    ],
}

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

max_file_size = 5 * 1024 * 1024  # 5 MB

UPLOAD_ERROR_MESSAGES = {
    "invalid_extension": (
        "Unsupported file type. Allowed types: .py, .js, .ts, .java, .cpp, .txt"
    ),
    "blocked_file": "Executable files are not allowed.",
    "invalid_mime": "Invalid MIME type detected.",
}


def normalize_extension(extension: str) -> str:
    """Normalize and validate a file extension string.

    Ensures ``extension`` is a non-empty string with a leading dot and no null
    bytes or path separators, returning the lowercased extension.
    """
    if not isinstance(extension, str):
        raise ValueError(UPLOAD_ERROR_MESSAGES["invalid_extension"])
    cleaned = extension.strip().lower()
    if (
        not cleaned
        or not cleaned.startswith(".")
        or len(cleaned) < 2
        or "\x00" in cleaned
        or "/" in cleaned
        or "\\" in cleaned
    ):
        raise ValueError(UPLOAD_ERROR_MESSAGES["invalid_extension"])
    return cleaned


def is_allowed_mime_type(extension: str, mime_type: str) -> bool:
    """Return True when ``mime_type`` is allowed for ``extension``."""
    if not isinstance(mime_type, str):
        return False
    try:
        normalized_ext = normalize_extension(extension)
    except ValueError:
        return False
    cleaned_mime = mime_type.strip().lower()
    if not cleaned_mime:
        return False
    return cleaned_mime in ALLOWED_MIME_TYPES.get(normalized_ext, [])


def validate_upload_size(size_bytes: int) -> int:
    """Validate an uploaded file size against ``[0, max_file_size]``."""
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int):
        raise ValueError("File size must be an integer number of bytes.")
    if size_bytes < 0:
        raise ValueError("File size cannot be negative.")
    if size_bytes > max_file_size:
        raise ValueError(
            f"File size should not exceed {max_file_size / (1024 * 1024)} MB"
        )
    return size_bytes
