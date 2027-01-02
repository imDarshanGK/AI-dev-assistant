"""Observability logging tests for OSV.dev batch lookups."""

from __future__ import annotations

import logging
from unittest.mock import Mock, patch

import pytest
import requests
from app.services.osv import OSVLookupError, query_osv_dependencies

_SAMPLE_DEP = [{"name": "requests", "version": "2.32.3", "ecosystem": "PyPI"}]


def _response(payload):
    response = Mock()
    response.json.return_value = payload
    return response


def test_successful_batch_logs_info_summary(caplog):
    payload = {
        "results": [
            {
                "vulns": [
                    {
                        "id": "GHSA-test-1234",
                        "summary": "Example advisory",
                    }
                ]
            }
        ]
    }
    with (
        caplog.at_level(logging.INFO, logger="app.services.osv"),
        patch("app.services.osv.requests.post", return_value=_response(payload)),
    ):
        query_osv_dependencies(_SAMPLE_DEP)

    assert any(
        record.levelno == logging.INFO
        and "batch_size=1" in record.message
        and "advisories=1" in record.message
        and "elapsed_ms=" in record.message
        for record in caplog.records
    )


def test_request_failure_logs_warning(caplog):
    response = Mock()
    response.raise_for_status.side_effect = requests.Timeout("timed out")

    with (
        caplog.at_level(logging.WARNING, logger="app.services.osv"),
        patch("app.services.osv.requests.post", return_value=response),
        pytest.raises(OSVLookupError),
    ):
        query_osv_dependencies(_SAMPLE_DEP)

    assert any(
        record.levelno == logging.WARNING and "timed out" in record.message
        for record in caplog.records
    )


def test_invalid_batch_response_logs_warning(caplog):
    with (
        caplog.at_level(logging.WARNING, logger="app.services.osv"),
        patch("app.services.osv.requests.post", return_value=_response({"results": []})),
        pytest.raises(OSVLookupError, match="invalid batch response"),
    ):
        query_osv_dependencies(_SAMPLE_DEP)

    assert any(
        record.levelno == logging.WARNING
        and "invalid batch response" in record.message
        for record in caplog.records
    )


def test_invalid_advisory_logs_warning(caplog):
    payload = {"results": [{"vulns": [{}]}]}
    with (
        caplog.at_level(logging.WARNING, logger="app.services.osv"),
        patch("app.services.osv.requests.post", return_value=_response(payload)),
        pytest.raises(OSVLookupError, match="without an ID"),
    ):
        query_osv_dependencies(_SAMPLE_DEP)

    assert any(
        record.levelno == logging.WARNING
        and "without a valid ID" in record.message
        for record in caplog.records
    )
