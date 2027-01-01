"""Build a small CycloneDX SBOM from supported dependency manifests."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote
from uuid import uuid4

_REQUIREMENT = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*==\s*"
    r"([A-Za-z0-9][A-Za-z0-9.!+_-]*)$"
)


def is_dependency_manifest(filename: str) -> bool:
    """Return whether a ZIP member is a manifest supported by this inventory."""
    return filename.rsplit("/", 1)[-1].lower() in {
        "package-lock.json",
        "requirements.txt",
    }


def _component(
    name: str, version: str, ecosystem: str, source_file: str
) -> dict[str, str]:
    return {
        "name": name,
        "version": version,
        "ecosystem": ecosystem,
        "source_file": source_file,
    }


def _parse_requirements(content: str, source_file: str) -> list[dict[str, str]]:
    components = []
    for raw_line in content.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        requirement = _REQUIREMENT.fullmatch(line.split(";", 1)[0].strip())
        if requirement:
            components.append(
                _component(
                    requirement.group(1),
                    requirement.group(2),
                    "PyPI",
                    source_file,
                )
            )
    return components


def _npm_name_from_install_path(install_path: str) -> str | None:
    parts = install_path.split("/")
    for index in range(len(parts) - 1, -1, -1):
        if parts[index] != "node_modules" or index + 1 >= len(parts):
            continue
        name = parts[index + 1]
        if name.startswith("@"):
            if index + 2 >= len(parts):
                return None
            name = f"{name}/{parts[index + 2]}"
        return name
    return None


def _parse_npm_lock(content: str, source_file: str) -> list[dict[str, str]]:
    document = json.loads(content)
    if not isinstance(document, dict):
        raise ValueError("package-lock.json must contain a JSON object")

    components: list[dict[str, str]] = []
    packages = document.get("packages")
    if isinstance(packages, dict):
        for install_path, metadata in packages.items():
            if not isinstance(install_path, str) or not isinstance(metadata, dict):
                continue
            name = _npm_name_from_install_path(install_path)
            version = metadata.get("version")
            if (
                name
                and isinstance(version, str)
                and version
                and not metadata.get("link")
            ):
                components.append(_component(name, version, "npm", source_file))
        return components

    def walk(dependencies: object) -> None:
        if not isinstance(dependencies, dict):
            return
        for name, metadata in dependencies.items():
            if not isinstance(name, str) or not isinstance(metadata, dict):
                continue
            version = metadata.get("version")
            if isinstance(version, str) and version:
                components.append(_component(name, version, "npm", source_file))
            walk(metadata.get("dependencies"))

    walk(document.get("dependencies"))
    return components


def parse_dependency_manifest(filename: str, content: str) -> list[dict[str, str]]:
    """Extract exact package versions from supported lock/requirements files."""
    manifest = filename.rsplit("/", 1)[-1].lower()
    if manifest == "requirements.txt":
        return _parse_requirements(content, filename)
    if manifest == "package-lock.json":
        return _parse_npm_lock(content, filename)
    return []


def _package_url(component: dict[str, str]) -> str:
    ecosystem = component["ecosystem"]
    name = component["name"]
    version = quote(component["version"], safe=".-_~+")
    if ecosystem == "npm":
        package = quote(name, safe="/.-_~")
        return f"pkg:npm/{package}@{version}"
    normalized_name = re.sub(r"[-_.]+", "-", name).lower()
    return f"pkg:pypi/{quote(normalized_name, safe='.-_~')}@{version}"


def build_cyclonedx_sbom(
    components: list[dict[str, str]],
) -> dict[str, Any] | None:
    """Build a CycloneDX 1.5 SBOM, or ``None`` if no pinned packages were found."""
    unique_components: dict[str, dict[str, str]] = {}
    for component in components:
        purl = _package_url(component)
        unique_components[purl] = {
            "type": "library",
            "bom-ref": purl,
            "name": component["name"],
            "version": component["version"],
            "purl": purl,
        }

    if not unique_components:
        return None

    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": f"urn:uuid:{uuid4()}",
        "version": 1,
        "metadata": {"timestamp": datetime.now(timezone.utc).isoformat()},
        "components": [unique_components[purl] for purl in sorted(unique_components)],
    }
