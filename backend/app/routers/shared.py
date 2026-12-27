"""Request handling shared by the single-analysis routers."""

from __future__ import annotations

from fastapi import HTTPException

from ..sanitize import sanitize_code_input, sanitize_language_hint
from ..schemas import CodeRequest


def prepare_code_request(req: CodeRequest) -> tuple[str, str | None]:
    """Return the sanitized ``(code, language_hint)`` for a request.

    Raises:
        HTTPException: 422 if nothing but whitespace is left in ``code``
            after null bytes and ANSI escape sequences are removed.
    """
    code = sanitize_code_input(req.code).strip()
    if not code:
        raise HTTPException(status_code=422, detail="code must not be empty")
    return code, sanitize_language_hint(req.language)
