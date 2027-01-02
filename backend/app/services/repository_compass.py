"""Build a repository map from source files already accepted by ZIP analysis."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

_PYTHON_IMPORT = re.compile(
    r"^\s*(?:from\s+([.\w]+)\s+import\b|import\s+([\w.]+))", re.MULTILINE
)
_JS_IMPORT = re.compile(
    r"""(?:\b(?:import|export)\b[^;\n]*?\bfrom\s*|\bimport\s*|\brequire\s*\()\s*["']([^"']+)["']""",
    re.MULTILINE,
)
_JAVA_IMPORT = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+);", re.MULTILINE)
_C_INCLUDE = re.compile(r'^\s*#\s*include\s+"([^"]+)"', re.MULTILINE)
_MODULE_SUFFIXES = (
    ".py",
    ".js",
    ".ts",
    ".java",
    ".cpp",
    ".cc",
    ".cxx",
    ".c",
    ".h",
    ".hpp",
    ".rs",
    ".kt",
)
_INDEX_SUFFIXES = (".py", ".js", ".ts")
_ENTRY_POINT_NAMES = {
    "__main__.py",
    "app.py",
    "cli.py",
    "index.js",
    "index.ts",
    "main.js",
    "main.py",
    "main.ts",
    "main.kt",
    "main.java",
    "manage.py",
    "server.js",
    "server.ts",
}


def _python_module_path(module: str, source_path: str) -> str | None:
    if module.startswith("."):
        dots = len(module) - len(module.lstrip("."))
        suffix = module[dots:]
        parent = list(PurePosixPath(source_path).parent.parts)
        package = parent
        keep = max(0, len(package) - dots + 1)
        parts = package[:keep]
        if suffix:
            parts.extend(suffix.split("."))
        return "/".join(parts)
    return module.replace(".", "/")


def _resolve_module(candidate: str, known_paths: set[str]) -> str | None:
    normalized = str(PurePosixPath(candidate))
    possible = [normalized]
    if PurePosixPath(normalized).suffix:
        possible.extend(normalized + suffix for suffix in _MODULE_SUFFIXES)
    else:
        possible.extend(normalized + suffix for suffix in _MODULE_SUFFIXES)
        possible.extend(f"{normalized}/__init__.py" for _ in (0,))
        possible.extend(f"{normalized}/index{suffix}" for suffix in _INDEX_SUFFIXES)
    return next((path for path in possible if path in known_paths), None)


def _local_imports(
    source_path: str, source: str, known_paths: set[str]
) -> list[dict[str, object]]:
    references: list[tuple[int, str, str, str]] = []
    suffix = PurePosixPath(source_path).suffix.lower()
    if suffix == ".py":
        for match in _PYTHON_IMPORT.finditer(source):
            module = match.group(1) or match.group(2)
            if not module:
                continue
            references.append(
                (source.count("\n", 0, match.start()) + 1, module, "python", "import")
            )
    elif suffix in {".js", ".ts"}:
        for match in _JS_IMPORT.finditer(source):
            module = match.group(1)
            if module.startswith("."):
                references.append(
                    (
                        source.count("\n", 0, match.start()) + 1,
                        module,
                        "relative",
                        "import",
                    )
                )
    elif suffix in {".java", ".kt"}:
        for match in _JAVA_IMPORT.finditer(source):
            references.append(
                (
                    source.count("\n", 0, match.start()) + 1,
                    match.group(1),
                    "module",
                    "import",
                )
            )
    elif suffix in {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp"}:
        for match in _C_INCLUDE.finditer(source):
            references.append(
                (
                    source.count("\n", 0, match.start()) + 1,
                    match.group(1),
                    "include",
                    "include",
                )
            )

    parent = PurePosixPath(source_path).parent
    relationships: list[dict[str, object]] = []
    seen: set[tuple[str, int]] = set()
    for line, module, resolver, relationship_kind in references:
        if resolver == "python":
            module_path = _python_module_path(module, source_path)
            if module_path is None:
                continue
            target = _resolve_module(module_path, known_paths)
        elif resolver == "module":
            target = _resolve_module(module.replace(".", "/"), known_paths)
        elif resolver == "include":
            target = _resolve_module(
                str(parent / module), known_paths
            ) or _resolve_module(module, known_paths)
        else:
            target = _resolve_module(str(parent / module), known_paths)
        if target is None or target == source_path or (target, line) in seen:
            continue
        seen.add((target, line))
        relationships.append(
            {
                "source": source_path,
                "target": target,
                "line": line,
                "kind": relationship_kind,
            }
        )
    return relationships


def build_repository_compass(
    analyzed_files: list[dict[str, object]], source_by_path: dict[str, str]
) -> dict[str, object]:
    """Return file facts and imports that resolve within the analyzed source set."""
    known_paths = {
        str(item["filename"])
        for item in analyzed_files
        if isinstance(item.get("filename"), str)
    }
    files: list[dict[str, object]] = []
    entry_points: list[str] = []
    relationships: list[dict[str, object]] = []

    for item in analyzed_files:
        path = str(item["filename"])
        analysis = item.get("analysis")
        if not isinstance(analysis, dict):
            continue
        explanation = analysis.get("explanation")
        debugging = analysis.get("debugging")
        suggestions = analysis.get("suggestions")
        if not all(
            isinstance(value, dict) for value in (explanation, debugging, suggestions)
        ):
            continue

        name = PurePosixPath(path).name.lower()
        candidate = name in _ENTRY_POINT_NAMES
        if candidate:
            entry_points.append(path)
        issues = debugging.get("issues")
        complexity = explanation.get("cyclomatic_complexity")
        files.append(
            {
                "path": path,
                "language": item.get("language", "Unknown"),
                "size_bytes": item.get("size_bytes", 0),
                "summary": explanation.get("summary", ""),
                "score": suggestions.get("overall_score", 0),
                "complexity": complexity if isinstance(complexity, int) else None,
                "issue_count": len(issues) if isinstance(issues, list) else 0,
                "entry_point_candidate": candidate,
            }
        )
        relationships.extend(
            _local_imports(path, source_by_path.get(path, ""), known_paths)
        )

    relationships.sort(
        key=lambda edge: (str(edge["source"]), int(edge["line"]), str(edge["target"]))
    )
    return {
        "files": files,
        "entry_points": sorted(entry_points),
        "relationships": relationships,
        "scope_note": (
            "Static map of supported source files analyzed from this ZIP only. "
            "Entry points are filename-based candidates; import links appear only "
            "when they resolve to another analyzed file. No uploaded code was executed."
        ),
    }
