"""Tests for dependency manifest inventory and CycloneDX output."""

from __future__ import annotations

import json

import pytest
from app.services.sbom import build_cyclonedx_sbom, parse_dependency_manifest


def test_requirements_inventory_contains_only_exact_versions():
    components = parse_dependency_manifest(
        "backend/requirements.txt",
        """
        requests[security]==2.32.3
        flask==3.0.0 ; python_version >= "3.10"
        urllib3>=2.0
        -r local-requirements.txt
        """,
    )

    assert components == [
        {
            "name": "requests",
            "version": "2.32.3",
            "ecosystem": "PyPI",
            "source_file": "backend/requirements.txt",
        },
        {
            "name": "flask",
            "version": "3.0.0",
            "ecosystem": "PyPI",
            "source_file": "backend/requirements.txt",
        },
    ]


def test_npm_v3_lock_includes_scoped_and_nested_packages_but_not_links():
    lock = {
        "lockfileVersion": 3,
        "packages": {
            "": {"name": "app"},
            "node_modules/lodash": {"version": "4.17.21"},
            "node_modules/@scope/pkg": {"version": "1.2.3"},
            "node_modules/parent/node_modules/dependency": {"version": "2.0.0"},
            "node_modules/workspace": {"resolved": "packages/workspace", "link": True},
        },
    }

    components = parse_dependency_manifest("package-lock.json", json.dumps(lock))

    assert {(item["name"], item["version"]) for item in components} == {
        ("lodash", "4.17.21"),
        ("@scope/pkg", "1.2.3"),
        ("dependency", "2.0.0"),
    }


def test_npm_v1_lock_reads_nested_dependency_tree():
    lock = {
        "lockfileVersion": 1,
        "dependencies": {
            "parent": {
                "version": "1.0.0",
                "dependencies": {"nested": {"version": "2.0.0"}},
            }
        },
    }

    components = parse_dependency_manifest("package-lock.json", json.dumps(lock))

    assert [(item["name"], item["version"]) for item in components] == [
        ("parent", "1.0.0"),
        ("nested", "2.0.0"),
    ]


def test_cyclonedx_sbom_deduplicates_packages_and_encodes_purls():
    components = [
        {
            "name": "requests",
            "version": "2.32.3",
            "ecosystem": "PyPI",
            "source_file": "requirements.txt",
        },
        {
            "name": "requests",
            "version": "2.32.3",
            "ecosystem": "PyPI",
            "source_file": "dev-requirements.txt",
        },
        {
            "name": "@scope/pkg",
            "version": "1.2.3",
            "ecosystem": "npm",
            "source_file": "package-lock.json",
        },
    ]

    sbom = build_cyclonedx_sbom(components)

    assert sbom is not None
    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert len(sbom["components"]) == 2
    assert {item["purl"] for item in sbom["components"]} == {
        "pkg:pypi/requests@2.32.3",
        "pkg:npm/%40scope/pkg@1.2.3",
    }


def test_empty_inventory_has_no_sbom():
    assert build_cyclonedx_sbom([]) is None


def test_invalid_npm_lock_is_rejected():
    with pytest.raises(json.JSONDecodeError):
        parse_dependency_manifest("package-lock.json", "{not-json")
