"""Input validation and edge-case tests for OSV.dev batch lookups."""

from __future__ import annotations

from unittest.mock import Mock, patch

import pytest
from app.services.osv import (
    SUMMARY_MAX_LENGTH,
    OSVLookupError,
    query_osv_dependencies,
)

_SAMPLE_DEP = [{"name": "requests", "version": "2.32.3", "ecosystem": "PyPI"}]


def _response(payload):
    response = Mock()
    response.json.return_value = payload
    return response


@pytest.mark.parametrize(
    "bad_dep",
    [
        "not-a-dict",
        {"ecosystem": "PyPI", "version": "1.0.0"},
        {"name": "requests", "version": "1.0.0"},
        {"name": "requests", "ecosystem": "PyPI"},
        {"name": "   ", "ecosystem": "PyPI", "version": "1.0.0"},
        {"name": 123, "ecosystem": "PyPI", "version": "1.0.0"},
    ],
)
def test_invalid_dependency_raises_value_error_without_network_call(bad_dep):
    with (
        patch("app.services.osv.requests.post") as post,
        pytest.raises(ValueError, match="Dependency at index 0"),
    ):
        query_osv_dependencies([bad_dep])
    post.assert_not_called()


@pytest.mark.parametrize(
    "payload,match",
    [
        ("not-a-dict", "invalid batch response"),
        ({"results": "not-a-list"}, "invalid batch response"),
        ({"results": []}, "invalid batch response"),
        ({"results": ["not-a-dict"]}, "invalid package result"),
        ({"results": [{"vulns": "not-a-list"}]}, "invalid advisory data"),
        ({"results": [{"vulns": ["not-a-dict"]}]}, "invalid advisory"),
        ({"results": [{"vulns": [{"summary": "missing id"}]}]}, "without an ID"),
    ],
)
def test_malformed_osv_payloads_raise_lookup_error(payload, match):
    with (
        patch("app.services.osv.requests.post", return_value=_response(payload)),
        pytest.raises(OSVLookupError, match=match),
    ):
        query_osv_dependencies(_SAMPLE_DEP)


def test_normalize_advisory_handles_fallbacks_and_bounds():
    long_details = "x" * (SUMMARY_MAX_LENGTH + 50)
    many_aliases = [f"CVE-2025-{i:04d}" for i in range(25)] + [123]
    payload = {
        "results": [
            {
                "vulns": [
                    {
                        "id": "GHSA/test 1",
                        "summary": "",
                        "details": long_details,
                        "database_specific": "not-a-dict",
                        "aliases": many_aliases,
                    }
                ]
            }
        ]
    }
    with patch("app.services.osv.requests.post", return_value=_response(payload)):
        results = query_osv_dependencies(_SAMPLE_DEP)

    advisory = results[0]["advisories"][0]
    assert advisory["summary"] == "x" * SUMMARY_MAX_LENGTH
    assert advisory["severity"] is None
    assert len(advisory["aliases"]) == 20
    assert all(isinstance(a, str) for a in advisory["aliases"])
    assert advisory["url"] == "https://osv.dev/vulnerability/GHSA%2Ftest%201"
