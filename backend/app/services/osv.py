"""On-demand vulnerability lookups against the OSV.dev batch API."""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import quote

import requests

logger = logging.getLogger(__name__)

OSV_QUERYBATCH_URL = "https://api.osv.dev/v1/querybatch"
OSV_BATCH_SIZE = 100
OSV_TIMEOUT_SECONDS = 15
SUMMARY_MAX_LENGTH = 500
_REQUIRED_FIELDS = ("name", "ecosystem", "version")


class OSVLookupError(RuntimeError):
    """Raised when OSV cannot provide a valid response."""


def _validate_dependency(dependency: Any, index: int) -> dict[str, str]:
    if not isinstance(dependency, dict):
        raise ValueError(f"Dependency at index {index} must be a dict.")
    for field in _REQUIRED_FIELDS:
        value = dependency.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(
                f"Dependency at index {index} must have a non-empty string '{field}'."
            )
    return dependency


def query_osv_dependencies(dependencies: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Query OSV for exact package versions, preserving input order and duplicates."""
    validated = [
        _validate_dependency(dependency, index)
        for index, dependency in enumerate(dependencies)
    ]

    results: list[dict[str, Any]] = []
    for offset in range(0, len(validated), OSV_BATCH_SIZE):
        batch = validated[offset : offset + OSV_BATCH_SIZE]
        queries = [
            {
                "package": {
                    "name": dependency["name"],
                    "ecosystem": dependency["ecosystem"],
                },
                "version": dependency["version"],
            }
            for dependency in batch
        ]

        start = time.monotonic()
        logger.debug("Querying OSV.dev batch", extra={"batch_size": len(batch)})
        try:
            response = requests.post(
                OSV_QUERYBATCH_URL,
                json={"queries": queries},
                timeout=OSV_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            elapsed_ms = round((time.monotonic() - start) * 1000, 2)
            logger.warning(
                "OSV.dev request failed: %s (batch_size=%d, elapsed_ms=%.2f)",
                exc,
                len(batch),
                elapsed_ms,
            )
            raise OSVLookupError(
                "OSV.dev is unavailable or returned invalid data."
            ) from exc

        elapsed_ms = round((time.monotonic() - start) * 1000, 2)
        batch_results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(batch_results, list) or len(batch_results) != len(batch):
            logger.warning(
                "OSV.dev returned an invalid batch response (batch_size=%d, elapsed_ms=%.2f)",
                len(batch),
                elapsed_ms,
            )
            raise OSVLookupError("OSV.dev returned an invalid batch response.")

        advisory_count = 0
        for dependency, item in zip(batch, batch_results):
            if not isinstance(item, dict):
                logger.warning("OSV.dev returned a non-dict package result")
                raise OSVLookupError("OSV.dev returned an invalid package result.")
            vulnerabilities = item.get("vulns", [])
            if not isinstance(vulnerabilities, list):
                logger.warning("OSV.dev returned non-list advisory data")
                raise OSVLookupError("OSV.dev returned invalid advisory data.")
            advisories = [
                _normalize_advisory(vulnerability) for vulnerability in vulnerabilities
            ]
            advisory_count += len(advisories)
            results.append({**dependency, "advisories": advisories})

        logger.info(
            "OSV.dev batch lookup completed (batch_size=%d, advisories=%d, elapsed_ms=%.2f)",
            len(batch),
            advisory_count,
            elapsed_ms,
        )

    return results


def _normalize_advisory(vulnerability: Any) -> dict[str, Any]:
    if not isinstance(vulnerability, dict):
        logger.warning("OSV.dev returned a non-dict advisory")
        raise OSVLookupError("OSV.dev returned an invalid advisory.")
    advisory_id = vulnerability.get("id")
    if not isinstance(advisory_id, str) or not advisory_id:
        logger.warning("OSV.dev returned an advisory without a valid ID")
        raise OSVLookupError("OSV.dev returned an advisory without an ID.")

    summary = vulnerability.get("summary")
    if not isinstance(summary, str) or not summary:
        summary = vulnerability.get("details")
    if not isinstance(summary, str):
        summary = ""

    database_specific = vulnerability.get("database_specific")
    severity = (
        database_specific.get("severity")
        if isinstance(database_specific, dict)
        else None
    )
    if not isinstance(severity, str):
        severity = None

    aliases = vulnerability.get("aliases", [])
    if not isinstance(aliases, list):
        aliases = []

    return {
        "id": advisory_id,
        "summary": summary[:SUMMARY_MAX_LENGTH],
        "severity": severity,
        "aliases": [alias for alias in aliases if isinstance(alias, str)][:20],
        "url": f"https://osv.dev/vulnerability/{quote(advisory_id, safe='')}",
    }
