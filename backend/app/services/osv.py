"""On-demand vulnerability lookups against the OSV.dev batch API."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import requests

OSV_QUERYBATCH_URL = "https://api.osv.dev/v1/querybatch"
OSV_BATCH_SIZE = 100
OSV_TIMEOUT_SECONDS = 15
SUMMARY_MAX_LENGTH = 500


class OSVLookupError(RuntimeError):
    """Raised when OSV cannot provide a valid response."""


def query_osv_dependencies(dependencies: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Query OSV for exact package versions, preserving input order and duplicates."""
    results: list[dict[str, Any]] = []
    for offset in range(0, len(dependencies), OSV_BATCH_SIZE):
        batch = dependencies[offset : offset + OSV_BATCH_SIZE]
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
        try:
            response = requests.post(
                OSV_QUERYBATCH_URL,
                json={"queries": queries},
                timeout=OSV_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            payload = response.json()
        except (requests.RequestException, ValueError) as exc:
            raise OSVLookupError(
                "OSV.dev is unavailable or returned invalid data."
            ) from exc

        batch_results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(batch_results, list) or len(batch_results) != len(batch):
            raise OSVLookupError("OSV.dev returned an invalid batch response.")

        for dependency, item in zip(batch, batch_results):
            if not isinstance(item, dict):
                raise OSVLookupError("OSV.dev returned an invalid package result.")
            vulnerabilities = item.get("vulns", [])
            if not isinstance(vulnerabilities, list):
                raise OSVLookupError("OSV.dev returned invalid advisory data.")
            advisories = [
                _normalize_advisory(vulnerability) for vulnerability in vulnerabilities
            ]
            results.append({**dependency, "advisories": advisories})

    return results


def _normalize_advisory(vulnerability: Any) -> dict[str, Any]:
    if not isinstance(vulnerability, dict):
        raise OSVLookupError("OSV.dev returned an invalid advisory.")
    advisory_id = vulnerability.get("id")
    if not isinstance(advisory_id, str) or not advisory_id:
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
