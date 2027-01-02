"""Line number tracking utilities for code analysis."""

from __future__ import annotations

import logging
import re
import time
from functools import wraps

from ..observability import (
    LINE_UTILS_OPERATION_DURATION_SECONDS,
    LINE_UTILS_OPERATIONS_TOTAL,
    metrics_enabled,
)

logger = logging.getLogger("app.services.line_utils")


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


def get_line_content(code: str, line_number: int) -> str:
    """Get text of specific line."""
    lines = code.splitlines()
    if 1 <= line_number <= len(lines):
        return lines[line_number - 1]
    return ""


def get_lines_range(code: str, start: int, end: int) -> list[str]:
    """Get lines from start to end (inclusive).

    Bounds outside the file are clamped. A range that ends before line 1 or
    before ``start`` is empty.
    """
    lines = code.splitlines()
    return lines[max(0, start - 1) : max(0, end)]


def _escape_script_tags(text: str) -> str:
    """Neutralize raw script tags in code snippets while retaining plain-text content."""
    text = re.sub(r"(?i)<\s*script\b", "&lt;script", text)
    text = re.sub(r"(?i)<\s*/\s*script\s*>", "&lt;/script&gt;", text)
    return text


@_observe_operation("format_code_snippet")
def format_code_snippet(
    code: str, line_numbers: list[int], context_lines: int = 2
) -> str:
    """
    Format code snippet with line numbers.
    Highlights specified lines with >>> prefix.
    """
    lines = code.splitlines()
    min_line = min(line_numbers) if line_numbers else 1
    max_line = max(line_numbers) if line_numbers else len(lines)

    # Add context
    start = max(0, min_line - 1 - context_lines)
    end = min(len(lines), max_line + context_lines)

    snippet = ""
    for idx in range(start, end):
        line_num = idx + 1
        marker = ">>> " if line_num in line_numbers else "    "
        line = _escape_script_tags(lines[idx])
        snippet += f"{marker}{line_num}: {line}\n"

    return snippet


@_observe_operation("find_lines_matching_pattern")
def find_lines_matching_pattern(code: str, pattern: str) -> list[int]:
    """Find all line numbers matching regex pattern."""
    lines = code.splitlines()
    matches = []

    for idx, line in enumerate(lines, start=1):
        if re.search(pattern, line, re.IGNORECASE):
            matches.append(idx)

    return matches


def group_consecutive_lines(line_numbers: list[int]) -> list[tuple[int, int]]:
    """Group consecutive line numbers into ranges."""
    if not line_numbers:
        return []

    line_numbers = sorted(set(line_numbers))
    groups = []
    start = line_numbers[0]
    end = line_numbers[0]

    for line_num in line_numbers[1:]:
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
    if language == "Python":
        pattern = r"def\s+(\w+)\s*\([^)]*\)\s*(?:->\s*[^:]+)?\s*:"
    elif language in ("JavaScript", "TypeScript"):
        pattern = r"function\s+(\w+)|(\w+)\s*:\s*function|\(\s*\)\s*=>"
    elif language == "Java":
        pattern = (
            r"(public|private|protected)?\s+(static\s+)?(\w+)\s+(\w+)\s*\([^)]*\)\s*\{"
        )
    else:
        return []

    matches = list(re.finditer(pattern, code, re.MULTILINE))
    functions = []

    for i, match in enumerate(matches):
        start_line = code[: match.start()].count("\n") + 1

        # Find end: either next function or EOF
        if i + 1 < len(matches):
            end_line = code[: matches[i + 1].start()].count("\n")
        else:
            end_line = len(code.splitlines())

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


def _find_trailing_comment_lines(lines: list[str], language: str) -> set[int]:
    """Find lines where a comment follows code.

    Comment markers inside string literals are ignored. Strings and block
    comments that span several lines are tracked from one line to the next.
    """
    hash_comments = language in ("Python", "PHP")
    slash_comments = language != "Python"
    if language == "Python":
        quotes = ('"""', "'''", '"', "'")
    elif language in ("JavaScript", "TypeScript"):
        quotes = ('"', "'", "`")
    else:
        quotes = ('"""', '"', "'")

    found = set()
    closing = None  # What ends the string or block comment we are inside

    for line_num, line in enumerate(lines, start=1):
        has_code = False
        idx = 0
        while idx < len(line):
            if closing:
                if closing != "*/" and line[idx] == "\\":
                    idx += 2
                elif line.startswith(closing, idx):
                    idx += len(closing)
                    closing = None
                else:
                    idx += 1
                continue

            is_line_comment = (hash_comments and line[idx] == "#") or (
                slash_comments and line.startswith("//", idx)
            )
            is_block_comment = slash_comments and line.startswith("/*", idx)
            if is_line_comment or is_block_comment:
                if has_code:
                    found.add(line_num)
                if is_line_comment:
                    break
                closing = "*/"
                idx += 2
                continue

            quote = next((q for q in quotes if line.startswith(q, idx)), None)
            if quote:
                closing = quote
                idx += len(quote)
            else:
                # A backslash also hides the next character, as in the regex /\//
                idx += 2 if line[idx] == "\\" else 1
            has_code = has_code or quote is not None or not line[idx - 1].isspace()

        # A string in single or double quotes ends with its line
        if closing in ('"', "'"):
            closing = None

    return found


@_observe_operation("find_undocumented_lines")
def find_undocumented_lines(code: str, language: str = "Python") -> list[int]:
    """Find code lines that lack documentation/comments."""
    lines = code.splitlines()
    trailing_comments = _find_trailing_comment_lines(lines, language)
    undocumented = []

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()

        # Skip blank lines and pure comment lines
        if not stripped or stripped.startswith(("#", "//", "/*", "*", '"""', "'''")):
            continue

        # A comment after the code documents that line
        if idx in trailing_comments:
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
    stripped = line.strip()
    return stripped and not stripped.startswith(("#", "//", "/*", "*", '"""', "'''"))
