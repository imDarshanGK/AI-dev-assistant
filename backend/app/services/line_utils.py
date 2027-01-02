"""Line number tracking utilities for code analysis."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterable
from functools import wraps

from ..observability import (
    LINE_UTILS_OPERATION_DURATION_SECONDS,
    LINE_UTILS_OPERATIONS_TOTAL,
    metrics_enabled,
)

logger = logging.getLogger("app.services.line_utils")

_COMMENT_PREFIXES = ("#", "//", "/*", "*", '"""', "'''")


def _observe_operation(operation: str):
    """Record Prometheus count and duration metrics for a line_utils operation."""

    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            if not metrics_enabled():
                return func(*args, **kwargs)
            start_time = time.perf_counter()
            status = "success"
            try:
                return func(*args, **kwargs)
            except Exception as exc:
                status = "error"
                logger.warning(
                    "line_utils_operation_failed operation=%s error_type=%s",
                    operation,
                    type(exc).__name__,
                )
                raise
            finally:
                duration = time.perf_counter() - start_time
                LINE_UTILS_OPERATION_DURATION_SECONDS.labels(
                    operation=operation
                ).observe(duration)
                LINE_UTILS_OPERATIONS_TOTAL.labels(
                    operation=operation, status=status
                ).inc()

        return wrapper

    return decorator


def _require_str(value: object, name: str) -> str:
    if not isinstance(value, str):
        logger.warning(
            "line_utils_invalid_input param=%s expected=str actual=%s",
            name,
            type(value).__name__,
        )
        raise ValueError(f"{name} must be a string")
    return value


def _require_int(value: object, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        logger.warning(
            "line_utils_invalid_input param=%s expected=int actual=%s",
            name,
            type(value).__name__,
        )
        raise ValueError(f"{name} must be an integer")
    return value


def _require_int_list(values: object, name: str) -> list[int]:
    if isinstance(values, (str, bytes)) or not isinstance(values, Iterable):
        logger.warning(
            "line_utils_invalid_input param=%s expected=iterable_of_int actual=%s",
            name,
            type(values).__name__,
        )
        raise ValueError(f"{name} must be a collection of integers")
    return [_require_int(item, f"{name}[]") for item in values]


def get_line_content(code: str, line_number: int) -> str:
    """Get text of specific line."""
    text = _require_str(code, "code")
    target = _require_int(line_number, "line_number")
    lines = text.splitlines()
    if 1 <= target <= len(lines):
        return lines[target - 1]
    return ""


def get_lines_range(code: str, start: int, end: int) -> list[str]:
    """Get lines from start to end (inclusive).

    Bounds outside the file are clamped. A range that ends before line 1 or
    before ``start`` is empty.
    """
    text = _require_str(code, "code")
    start_line = _require_int(start, "start")
    end_line = _require_int(end, "end")
    lines = text.splitlines()
    return lines[max(0, start_line - 1) : max(0, end_line)]


def _escape_script_tags(text: str) -> str:
    """Neutralize raw script tags in code snippets while retaining plain-text content."""
    clean = _require_str(text, "text")
    clean = re.sub(r"(?i)<\s*script\b", "&lt;script", clean)
    clean = re.sub(r"(?i)<\s*/\s*script\s*>", "&lt;/script&gt;", clean)
    return clean


@_observe_operation("format_code_snippet")
def format_code_snippet(
    code: str, line_numbers: list[int], context_lines: int = 2
) -> str:
    """
    Format code snippet with line numbers.
    Highlights specified lines with >>> prefix.
    """
    text = _require_str(code, "code")
    targets = _require_int_list(line_numbers, "line_numbers")
    context = _require_int(context_lines, "context_lines")

    lines = text.splitlines()
    min_line = min(targets) if targets else 1
    max_line = max(targets) if targets else len(lines)

    # Add context
    start = max(0, min_line - 1 - context)
    end = min(len(lines), max_line + context)

    target_set = set(targets)
    snippet = ""
    for idx in range(start, end):
        line_num = idx + 1
        marker = ">>> " if line_num in target_set else "    "
        line = _escape_script_tags(lines[idx])
        snippet += f"{marker}{line_num}: {line}\n"

    return snippet


@_observe_operation("find_lines_matching_pattern")
def find_lines_matching_pattern(code: str, pattern: str) -> list[int]:
    """Find all line numbers matching regex pattern."""
    text = _require_str(code, "code")
    regex = _require_str(pattern, "pattern")

    try:
        compiled = re.compile(regex, re.IGNORECASE)
    except re.error as exc:
        logger.warning(
            "line_utils_invalid_regex error_type=%s",
            type(exc).__name__,
        )
        raise

    lines = text.splitlines()
    matches = []

    for idx, line in enumerate(lines, start=1):
        if compiled.search(line):
            matches.append(idx)

    return matches


def group_consecutive_lines(line_numbers: list[int]) -> list[tuple[int, int]]:
    """Group consecutive line numbers into ranges."""
    clean_numbers = _require_int_list(line_numbers, "line_numbers")
    if not clean_numbers:
        return []

    sorted_numbers = sorted(set(clean_numbers))
    groups = []
    start = sorted_numbers[0]
    end = sorted_numbers[0]

    for line_num in sorted_numbers[1:]:
        if line_num == end + 1:
            end = line_num
        else:
            groups.append((start, end))
            start = line_num
            end = line_num

    groups.append((start, end))
    return groups


@_observe_operation("find_function_lines")
def find_function_lines(code: str, language: str = "Python") -> list[dict]:
    """Find all function definitions with their line ranges."""
    text = _require_str(code, "code")
    lang = _require_str(language, "language")

    if lang == "Python":
        pattern = r"def\s+(\w+)\s*\([^)]*\)\s*(?:->\s*[^:]+)?\s*:"
    elif lang in ("JavaScript", "TypeScript"):
        pattern = r"function\s+(\w+)|(\w+)\s*:\s*function|\(\s*\)\s*=>"
    elif lang == "Java":
        pattern = (
            r"(public|private|protected)?\s+(static\s+)?(\w+)\s+(\w+)\s*\([^)]*\)\s*\{"
        )
    else:
        return []

    matches = list(re.finditer(pattern, text, re.MULTILINE))
    functions = []
    total_lines = len(text.splitlines())

    for i, match in enumerate(matches):
        start_line = text[: match.start()].count("\n") + 1

        # Find end: either next function or EOF
        if i + 1 < len(matches):
            end_line = text[: matches[i + 1].start()].count("\n")
        else:
            end_line = total_lines

        func_name = next((g for g in match.groups() if g), "anonymous")
        functions.append(
            {
                "name": func_name,
                "start_line": start_line,
                "end_line": end_line,
                "length": end_line - start_line + 1,
            }
        )

    return functions


@_observe_operation("find_undocumented_lines")
def find_undocumented_lines(code: str) -> list[int]:
    """Find code lines that lack documentation/comments."""
    text = _require_str(code, "code")
    lines = text.splitlines()
    undocumented = []

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()

        # Skip blank lines and pure comment lines
        if not stripped or stripped.startswith(_COMMENT_PREFIXES):
            continue

        # Check if there's a comment within last 2 lines
        has_comment = False
        for offset in range(-2, 1):
            check_idx = idx + offset - 1
            if 0 <= check_idx < len(lines):
                check_line = lines[check_idx].strip()
                if check_line.startswith(("#", "//", "/*")):
                    has_comment = True
                    break

        if not has_comment:
            undocumented.append(idx)

    return undocumented


def is_code_line(line: str) -> bool:
    """Check if line is actual code (not comment/blank)."""
    text = _require_str(line, "line")
    stripped = text.strip()
    return bool(stripped and not stripped.startswith(_COMMENT_PREFIXES))
