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
    observed_phrase = (
        f"at least {observed_text}" if is_lower_bound else observed_text
    )
    return f"{label} ({observed_phrase}; max {limit_text})."


UPLOAD_ERROR_MESSAGES = {
    "invalid_extension": (
        "Unsupported file type. " "Allowed types: .py, .js, .ts, .java, .cpp"
    ),
    "blocked_file": "Executable files are not allowed.",
    "invalid_mime": "Invalid MIME type detected.",
}
