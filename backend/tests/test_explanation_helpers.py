"""Unit tests for shared router helpers in backend/app/routers/_code_endpoint.py."""

from __future__ import annotations

import logging
import os
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.routers import _code_endpoint  # noqa: E402
from app.schemas import CodeRequest  # noqa: E402


def test_extract_sanitized_code_cleans_valid_payload_and_rejects_empty(caplog):
    test_logger = logging.getLogger("test.code_endpoint.extract")
    req = CodeRequest(
        code="\x1b[31mprint(1)\x00\x1b[0m",
        language="  python\x07\x1b[31m ",
    )
    code, hint = _code_endpoint.extract_sanitized_code(
        req,
        test_logger,
        rejected_event="explanation_request_rejected",
    )
    assert code == "print(1)"
    assert hint == "python"

    empty_req = CodeRequest(code="\x1b[31m\x1b[0m", language="   ")
    with caplog.at_level(logging.WARNING, logger="test.code_endpoint.extract"):
        with pytest.raises(HTTPException) as exc_info:
            _code_endpoint.extract_sanitized_code(
                empty_req,
                test_logger,
                rejected_event="explanation_request_rejected",
            )
    assert exc_info.value.status_code == 422
    assert exc_info.value.detail == "code must not be empty"
    assert any(
        "explanation_request_rejected reason=empty_code" in r.message
        for r in caplog.records
    )


def test_map_code_analysis_error_maps_all_variants(caplog):
    test_logger = logging.getLogger("test.code_endpoint.map")

    passthrough = HTTPException(status_code=418, detail="teapot")
    assert (
        _code_endpoint.map_code_analysis_error(
            passthrough,
            test_logger,
            prefix="explanation",
            language_hint="python",
            timeout_detail="timeout",
            invalid_detail="invalid",
            failure_detail="failed",
        )
        is passthrough
    )

    with caplog.at_level(logging.DEBUG, logger="test.code_endpoint.map"):
        timeout_exc = _code_endpoint.map_code_analysis_error(
            TimeoutError("SECRET_TIMEOUT"),
            test_logger,
            prefix="explanation",
            language_hint=None,
            timeout_detail="Explanation analysis timed out.",
            invalid_detail="Invalid input.",
            failure_detail="Failed.",
        )
        value_exc = _code_endpoint.map_code_analysis_error(
            ValueError("bad language"),
            test_logger,
            prefix="explanation",
            language_hint="python",
            timeout_detail="Explanation analysis timed out.",
            invalid_detail="Invalid input.",
            failure_detail="Failed.",
        )
        generic_exc = _code_endpoint.map_code_analysis_error(
            RuntimeError("SECRET_INTERNAL"),
            test_logger,
            prefix="explanation",
            language_hint="python",
            timeout_detail="Explanation analysis timed out.",
            invalid_detail="Invalid input.",
            failure_detail="Failed.",
        )

    assert timeout_exc.status_code == 504
    assert timeout_exc.detail == "Explanation analysis timed out."
    assert value_exc.status_code == 422
    assert value_exc.detail == "bad language"
    assert generic_exc.status_code == 500
    assert generic_exc.detail == "Failed."
    assert "SECRET_TIMEOUT" not in caplog.text


def test_execute_code_analysis_success_and_invalid_shape(caplog):
    test_logger = logging.getLogger("test.code_endpoint.exec")

    with caplog.at_level(logging.INFO, logger="test.code_endpoint.exec"):
        ok = _code_endpoint.execute_code_analysis(
            code="x = 1",
            language_hint="python",
            detect_fn=lambda code, hint: "Python",
            run_fn=lambda code, lang: {"language": lang, "code": code},
            router_logger=test_logger,
            prefix="explanation",
            timeout_detail="timeout",
            invalid_detail="invalid",
            failure_detail="failed",
        )
    assert ok == {"language": "Python", "code": "x = 1"}
    assert any(
        "explanation_completed language=Python code_length=5 duration_ms=" in r.message
        for r in caplog.records
    )

    with (
        caplog.at_level(logging.ERROR, logger="test.code_endpoint.exec"),
        pytest.raises(HTTPException) as exc_info,
    ):
        _code_endpoint.execute_code_analysis(
            code="x = 1",
            language_hint=None,
            detect_fn=lambda _code, _hint: "Python",
            run_fn=lambda _code, _lang: ["unexpected-list"],  # type: ignore[arg-type]
            router_logger=test_logger,
            prefix="explanation",
            timeout_detail="timeout",
            invalid_detail="invalid",
            failure_detail="Failed to generate code explanation.",
        )
    assert exc_info.value.status_code == 500
    assert any(
        "explanation_invalid_response_shape result_type=list code_length=5 duration_ms="
        in r.message
        for r in caplog.records
    )
