"""Tests for bounded, exact-version OSV.dev batch lookups."""

from __future__ import annotations

from unittest.mock import Mock, patch

import pytest
import requests
from app.services.osv import (
    OSV_BATCH_SIZE,
    OSV_QUERYBATCH_URL,
    OSVLookupError,
    query_osv_dependencies,
)


def _response(results):
    response = Mock()
    response.json.return_value = {"results": results}
    return response


def test_query_osv_dependencies_maps_advisories_to_exact_coordinates():
    dependency = {"name": "requests", "version": "2.32.3", "ecosystem": "PyPI"}
    response = _response(
        [
            {
                "vulns": [
                    {
                        "id": "GHSA-test-1234",
                        "summary": "<untrusted summary>",
                        "database_specific": {"severity": "HIGH"},
                        "aliases": ["CVE-2025-1234"],
                    }
                ]
            }
        ]
    )

    with patch("app.services.osv.requests.post", return_value=response) as post:
        results = query_osv_dependencies([dependency])

    post.assert_called_once_with(
        OSV_QUERYBATCH_URL,
        json={
            "queries": [
                {
                    "package": {"name": "requests", "ecosystem": "PyPI"},
                    "version": "2.32.3",
                }
            ]
        },
        timeout=15,
    )
    assert results == [
        {
            **dependency,
            "advisories": [
                {
                    "id": "GHSA-test-1234",
                    "summary": "<untrusted summary>",
                    "severity": "HIGH",
                    "aliases": ["CVE-2025-1234"],
                    "url": "https://osv.dev/vulnerability/GHSA-test-1234",
                }
            ],
        }
    ]


def test_query_osv_dependencies_splits_large_batches():
    dependencies = [
        {"name": f"package-{index}", "version": "1.0.0", "ecosystem": "npm"}
        for index in range(OSV_BATCH_SIZE + 1)
    ]
    responses = [
        _response([{} for _ in dependencies[:OSV_BATCH_SIZE]]),
        _response([{}]),
    ]

    with patch("app.services.osv.requests.post", side_effect=responses) as post:
        results = query_osv_dependencies(dependencies)

    assert post.call_count == 2
    assert len(results) == len(dependencies)
    assert results[0]["name"] == "package-0"
    assert results[-1]["name"] == f"package-{OSV_BATCH_SIZE}"


def test_query_osv_dependencies_does_not_return_success_for_service_failure():
    response = Mock()
    response.raise_for_status.side_effect = requests.HTTPError("service unavailable")

    with (
        patch("app.services.osv.requests.post", return_value=response),
        pytest.raises(OSVLookupError, match="unavailable"),
    ):
        query_osv_dependencies(
            [{"name": "requests", "version": "2.32.3", "ecosystem": "PyPI"}]
        )
