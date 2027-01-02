"""Full analysis router - POST /analyze/, /analyze/stream/, GET /analyze/stream, and /analyze/zip/."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import zipfile
import zlib
from io import BytesIO
from pathlib import PurePosixPath

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from ..observability import (
    ANALYZE_CACHE_REQUESTS_TOTAL,
    ANALYZE_UNCACHED_DURATION_SECONDS,
    ENDPOINT_ANALYZE,
    ENDPOINT_ANALYZE_STREAM,
    ENDPOINT_ANALYZE_ZIP,
    metrics_enabled,
    observe_analyze_latency,
)
from ..sanitize import sanitize_code_input, sanitize_language_hint
from ..schemas import (
    AnalyzeResponse,
    CodeRequest,
    DependencyAuditRequest,
    DependencyAuditResponse,
    ZipAnalyzeResponse,
)
from ..services.cache import cache
from ..services.code_assistant import (
    detect_language,
    full_analysis,
    hybrid_analysis,
    run_bug_detection,
    run_explanation,
    run_suggestions,
)
from ..services.llm_analysis import llm_analysis_client
from ..services.osv import OSVLookupError, query_osv_dependencies
from ..services.repository_compass import build_repository_compass
from ..services.sbom import (
    build_cyclonedx_sbom,
    is_dependency_manifest,
    parse_dependency_manifest,
)
from ..services.vulnerability_db import correlate_vulnerabilities

logger = logging.getLogger(__name__)
router = APIRouter()


def _map_analyze_exception(
    operation: str,
    exc: Exception,
    *,
    timeout_detail: str,
    generic_detail: str,
) -> HTTPException:
    """Convert an unexpected analysis failure into a safe HTTPException."""
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, TimeoutError):
        logger.error(
            "analyze_timed_out operation=%s error_type=%s",
            operation,
            type(exc).__name__,
        )
        return HTTPException(status_code=504, detail=timeout_detail)
    if isinstance(exc, ValueError):
        logger.warning(
            "analyze_invalid_input operation=%s error_type=%s",
            operation,
            type(exc).__name__,
        )
        detail = str(exc).strip() or "Invalid analysis input."
        return HTTPException(status_code=422, detail=detail)
    logger.exception(
        "analyze_failed operation=%s error_type=%s",
        operation,
        type(exc).__name__,
    )
    return HTTPException(status_code=500, detail=generic_detail)


_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no",
}

MAX_ZIP_FILES = 20
MAX_ZIP_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_ZIP_TOTAL_BYTES = 5 * 1024 * 1024
MAX_PER_FILE_BYTES = 2 * 1024 * 1024
MAX_SKIPPED_FILES = 20
_ZIP_READ_CHUNK_BYTES = 64 * 1024
MAX_DEPENDENCY_MANIFESTS = 20

# Bit 0 of a member's general purpose flags marks it as encrypted.
_ZIP_ENCRYPTED_FLAG = 0x1

# What `zipfile` raises for a member it cannot decompress: a bad CRC or
# truncated data, a compression method this build does not support, or
# corrupt compressed data.
_UNREADABLE_MEMBER_ERRORS = (
    zipfile.BadZipFile,
    NotImplementedError,
    RuntimeError,
    EOFError,
    OSError,
    zlib.error,
)

IGNORED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "__pycache__",
    "build",
    "cmakefiles",
    "debug",
    "dist",
    "node_modules",
    "release",
    "target",
    "x64",
}

SOURCE_EXTENSIONS = {
    ".py": "python",
    ".js": "javascript",
    ".ts": "typescript",
    ".java": "java",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".c": "cpp",
    ".h": "cpp",
    ".hpp": "cpp",
    ".php": "php",
    ".rs": "rust",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".txt": None,
}


def _prepare_code_request(
    code: str, language: str | None, *, empty_status: int = 422
) -> tuple[str, str | None]:
    """Sanitize code and language hint, raising HTTPException if code is blank."""
    sanitized_code = sanitize_code_input(code)
    if not sanitized_code.strip():
        raise HTTPException(
            status_code=empty_status, detail="code must not be empty or whitespace"
        )
    return sanitized_code, sanitize_language_hint(language)


def _sse_event(payload: dict) -> str:
    """Serialize a payload dict as an SSE data frame."""
    return f"data: {json.dumps(payload)}\n\n"


def _build_debugging_summary(raw_issues: list[dict]) -> dict:
    """Build the debugging summary block from raw detected issues."""
    errors = [i for i in raw_issues if i["severity"] == "error"]
    warnings = [i for i in raw_issues if i["severity"] == "warning"]
    infos = [i for i in raw_issues if i["severity"] == "info"]
    return {
        "issues": raw_issues,
        "summary": (
            f"Found {len(raw_issues)} issue(s): "
            f"{len(errors)} error(s), "
            f"{len(warnings)} warning(s), "
            f"{len(infos)} info."
            if raw_issues
            else "✅ No issues detected!"
        ),
        "clean": len(raw_issues) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "info_count": len(infos),
    }


def _build_streaming_response(code: str, language: str | None) -> StreamingResponse:
    """Return a configured SSE StreamingResponse for code analysis."""
    return StreamingResponse(
        _stream_analysis(code, language),
        media_type="text/event-stream",
        headers=_SSE_HEADERS,
    )


async def _stream_analysis(code: str, language_hint: str | None):
    """Yield SSE analysis events while observing full stream duration."""
    # Default outcome to error so aborted streams never look like clean runs.
    with observe_analyze_latency(
        ENDPOINT_ANALYZE_STREAM, initial_outcome="error"
    ) as timing:
        try:
            code = sanitize_code_input(code)
            language_hint = sanitize_language_hint(language_hint)

            t0 = time.perf_counter()
            language = detect_language(code, language_hint)

            # Explanation
            explanation = run_explanation(code, language)
            yield _sse_event({"type": "explanation", "data": explanation})
            await asyncio.sleep(0)

            # Debugging
            debugging = _build_debugging_summary(run_bug_detection(code, language))
            yield _sse_event({"type": "debugging", "data": debugging})
            await asyncio.sleep(0)

            # Suggestions
            suggestions = run_suggestions(code, language)
            yield _sse_event({"type": "suggestions", "data": suggestions})
            await asyncio.sleep(0)

            elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            done_payload = {
                "type": "done",
                "provider": "rule-based",
                "model": "qyverix-engine-v3",
                "analysis_time_ms": elapsed_ms,
            }
            yield _sse_event(done_payload)
            timing["outcome"] = "success"
        except Exception as exc:
            logger.exception(
                "analyze_stream_failed error_type=%s",
                type(exc).__name__,
            )
            error_payload = {
                "type": "error",
                "detail": "Failed to stream code analysis.",
            }
            yield _sse_event(error_payload)


def _project_grade(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 75:
        return "B"
    if score >= 60:
        return "C"
    if score >= 40:
        return "D"
    return "F"


def _safe_zip_name(name: str) -> str:
    return name.replace("\\", "/").lstrip("/")


def _is_safe_member(name: str) -> bool:
    path = PurePosixPath(name.replace("\\", "/"))
    has_drive = bool(path.parts and path.parts[0].endswith(":"))
    return not path.is_absolute() and ".." not in path.parts and not has_drive


def _is_ignored_member(name: str) -> bool:
    path = PurePosixPath(_safe_zip_name(name))
    return any(part.lower() in IGNORED_DIRS for part in path.parts)


def _add_skipped(skipped_files: list[str], reason: str) -> None:
    if len(skipped_files) < MAX_SKIPPED_FILES:
        skipped_files.append(reason)


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    """Decompress at most ``limit + 1`` bytes of an archive member.

    One byte over the limit is enough for the caller to tell that the member
    is too large without holding all of it in memory.
    """
    with archive.open(info) as member:
        return member.read(limit + 1)


@router.post(
    "/stream",
    summary="Stream analysis results section by section (SSE)",
    response_class=StreamingResponse,
)
async def analyze_stream(req: CodeRequest):
    code, language = _prepare_code_request(req.code, req.language)
    return _build_streaming_response(code, language)


@router.get(
    "/stream",
    summary="Stream analysis results section by section (SSE) — issue #128 spec",
    response_class=StreamingResponse,
)
async def analyze_stream_get(
    code: str = Query(..., description="Source code to analyze"),
    language: str | None = Query(None, description="Optional language hint"),
):
    _prepare_code_request(code, language, empty_status=400)
    try:
        validated = CodeRequest(code=code, language=language)
    except ValidationError as exc:
        detail = exc.errors()[0].get("msg", "Invalid code input")
        if detail.startswith("Value error, "):
            detail = detail.removeprefix("Value error, ")
        raise HTTPException(status_code=422, detail=detail) from exc
    return _build_streaming_response(
        sanitize_code_input(validated.code),
        sanitize_language_hint(validated.language),
    )


def _record_analyze_metrics(
    mode: str, outcome: str, duration_seconds: float | None = None
) -> None:
    """Record cache outcome and optional uncached latency for POST /analyze/."""
    if not metrics_enabled():
        return
    ANALYZE_CACHE_REQUESTS_TOTAL.labels(mode=mode, outcome=outcome).inc()
    if duration_seconds is not None:
        ANALYZE_UNCACHED_DURATION_SECONDS.labels(mode=mode).observe(duration_seconds)


@router.post(
    "/",
    response_model=AnalyzeResponse,
    summary="Run full analysis (explain + debug + suggest)",
)
async def analyze(req: CodeRequest, response: Response):
    """Run hybrid or rule-based analysis and export per-request latency."""
    code, language = _prepare_code_request(req.code, req.language)

    with observe_analyze_latency(ENDPOINT_ANALYZE, cache_status="miss") as timing:
        cache_input = f"{language or 'auto'}\n{code}"
        # Separate cache namespaces so hybrid and rule-only results never collide.
        mode_key = "hybrid" if llm_analysis_client.enabled else "rule-based"
        namespace = f"analyze:v2:{mode_key}"
        try:
            cached_payload = cache.get(namespace, cache_input)
        except Exception as exc:
            logger.warning(
                "analyze_cache_failed operation=get error_type=%s",
                type(exc).__name__,
            )
            cached_payload = None

        if cached_payload is not None:
            timing["cache_status"] = "hit"
            _record_analyze_metrics(mode_key, "hit")
            response.headers["X-Cache"] = "HIT"
            return cached_payload

        t0 = time.perf_counter()
        try:
            try:
                payload = await hybrid_analysis(code, language)
            except Exception as exc:
                raise _map_analyze_exception(
                    "analyze",
                    exc,
                    timeout_detail="Code analysis timed out.",
                    generic_detail="Failed to analyze code.",
                ) from exc

            if not isinstance(payload, dict) or not isinstance(
                payload.get("suggestions"), dict
            ):
                logger.error(
                    "analyze_invalid_response_shape result_type=%s",
                    type(payload).__name__,
                )
                raise HTTPException(status_code=500, detail="Failed to analyze code.")

            deps = payload.get("suggestions", {}).get("dependencies", [])
            if deps:
                try:
                    payload["vulnerabilities"] = await asyncio.to_thread(
                        correlate_vulnerabilities, deps
                    )
                except Exception as exc:
                    logger.warning(
                        "analyze_vuln_correlation_failed operation=analyze error_type=%s",
                        type(exc).__name__,
                    )
                    payload["vulnerabilities"] = []
            else:
                payload["vulnerabilities"] = []

            try:
                cache.set(namespace, cache_input, payload)
            except Exception as exc:
                logger.warning(
                    "analyze_cache_failed operation=set error_type=%s",
                    type(exc).__name__,
                )
        finally:
            _record_analyze_metrics(mode_key, "miss", time.perf_counter() - t0)

        response.headers["X-Cache"] = "MISS"
        return payload


@router.post(
    "/zip/",
    response_model=ZipAnalyzeResponse,
    summary="Run full analysis for source files in a ZIP",
)
async def analyze_zip(request: Request, file: UploadFile = File(...)):
    """Analyze up to 20 source files from an uploaded ZIP archive."""
    with observe_analyze_latency(ENDPOINT_ANALYZE_ZIP):
        return await _execute_zip_analysis(request, file)


@router.post(
    "/dependencies/audit",
    response_model=DependencyAuditResponse,
    summary="Check exact dependency versions against OSV.dev",
)
async def audit_dependencies(request: DependencyAuditRequest):
    """Look up exact package coordinates after an explicit client request."""
    coordinates = [dependency.model_dump() for dependency in request.dependencies]
    try:
        results = await asyncio.to_thread(query_osv_dependencies, coordinates)
    except OSVLookupError as exc:
        raise HTTPException(
            status_code=503,
            detail="OSV.dev vulnerability data is temporarily unavailable; no audit result was produced.",
        ) from exc

    findings_count = sum(len(result["advisories"]) for result in results)
    return {
        "audited_count": len(results),
        "findings_count": findings_count,
        "results": results,
    }


async def _read_zip_upload(request: Request, file: UploadFile) -> BytesIO:
    """Validate upload headers/filename and stream a bounded ZIP payload into memory."""
    max_mb = MAX_ZIP_UPLOAD_BYTES // (1024 * 1024)
    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            parsed_length = int(content_length)
        except ValueError as exc:
            logger.warning("analyze_zip_invalid_content_length")
            raise HTTPException(
                status_code=400,
                detail="Invalid Content-Length header",
            ) from exc
        if parsed_length > MAX_ZIP_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"ZIP file too large (max {max_mb}MB)",
            )

    filename = file.filename or ""
    if not filename.lower().endswith(".zip"):
        raise HTTPException(
            status_code=400,
            detail="Only .zip uploads are supported",
        )

    buffer = BytesIO()
    total_read = 0
    try:
        while chunk := await file.read(_ZIP_READ_CHUNK_BYTES):
            total_read += len(chunk)
            if total_read > MAX_ZIP_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"ZIP file exceeds size limit during upload (max {max_mb}MB)",
                )
            buffer.write(chunk)
    except HTTPException:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        logger.error("analyze_zip_read_failed error_type=%s", type(exc).__name__)
        raise HTTPException(
            status_code=400,
            detail="Failed to read uploaded ZIP file.",
        ) from exc

    if not buffer.getvalue():
        raise HTTPException(
            status_code=400,
            detail="Uploaded ZIP file is empty",
        )
    return buffer


async def _attach_zip_vulnerabilities(results: list[dict]) -> None:
    """Correlate unique dependencies across all ZIP files once and attach matches."""
    all_deps = sorted({dep for item in results for dep in item["_deps"]})
    if all_deps:
        try:
            all_vulns = await asyncio.to_thread(correlate_vulnerabilities, all_deps)
        except Exception as exc:
            logger.warning(
                "analyze_vuln_correlation_failed operation=zip_analysis error_type=%s",
                type(exc).__name__,
            )
            all_vulns = []
    else:
        all_vulns = []
    vulns_by_package: dict[str, list[dict]] = {}
    for vuln in all_vulns:
        vulns_by_package.setdefault(vuln["package"], []).append(vuln)

    for item in results:
        file_deps = item.pop("_deps")
        item["analysis"]["vulnerabilities"] = [
            vuln for dep in file_deps for vuln in vulns_by_package.get(dep, [])
        ]


async def _execute_zip_analysis(request: Request, file: UploadFile) -> dict:
    """Validate and analyze source files inside an uploaded ZIP archive."""
    buffer = await _read_zip_upload(request, file)

    try:
        archive = zipfile.ZipFile(buffer)
    except zipfile.BadZipFile as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid ZIP file",
        ) from exc

    t0 = time.perf_counter()

    results: list[dict] = []
    skipped_files: list[str] = []
    dependencies: list[dict[str, str]] = []
    dependency_manifest_count = 0
    total_size = 0

    with archive:
        members = [info for info in archive.infolist() if not info.is_dir()]

        if not members:
            raise HTTPException(
                status_code=400,
                detail="ZIP file does not contain any files",
            )

        for info in members:
            safe_name = _safe_zip_name(info.filename)
            ext = PurePosixPath(safe_name).suffix.lower()

            if _is_ignored_member(info.filename):
                continue

            if not _is_safe_member(info.filename):
                _add_skipped(
                    skipped_files,
                    f"{safe_name} (unsafe path)",
                )
                continue

            if is_dependency_manifest(safe_name):
                dependency_manifest_count += 1
                if dependency_manifest_count > MAX_DEPENDENCY_MANIFESTS:
                    _add_skipped(
                        skipped_files,
                        f"{safe_name} (dependency manifest limit reached)",
                    )
                    continue
                if info.file_size > MAX_PER_FILE_BYTES:
                    _add_skipped(
                        skipped_files,
                        f"{safe_name} (dependency manifest exceeds 2MB limit)",
                    )
                    continue
                if info.flag_bits & _ZIP_ENCRYPTED_FLAG:
                    _add_skipped(
                        skipped_files,
                        f"{safe_name} (password protected dependency manifest)",
                    )
                    continue
                try:
                    manifest_bytes = _read_member(archive, info, MAX_PER_FILE_BYTES)
                except _UNREADABLE_MEMBER_ERRORS:
                    _add_skipped(
                        skipped_files,
                        f"{safe_name} (could not read dependency manifest)",
                    )
                    continue
                if len(manifest_bytes) > MAX_PER_FILE_BYTES:
                    _add_skipped(
                        skipped_files,
                        f"{safe_name} (dependency manifest exceeds 2MB limit)",
                    )
                    continue
                try:
                    manifest = manifest_bytes.decode("utf-8")
                    dependencies.extend(parse_dependency_manifest(safe_name, manifest))
                except (UnicodeDecodeError, ValueError):
                    _add_skipped(
                        skipped_files,
                        f"{safe_name} (invalid dependency manifest)",
                    )
                continue

            if ext not in SOURCE_EXTENSIONS:
                _add_skipped(
                    skipped_files,
                    f"{safe_name} (unsupported file type)",
                )
                continue

            if len(results) >= MAX_ZIP_FILES:
                _add_skipped(
                    skipped_files,
                    f"{safe_name} (file limit reached)",
                )
                continue

            # The size limits are applied to the size the archive declares, and
            # the read is capped as well, so an oversized member is rejected
            # before it is decompressed into memory.
            if info.file_size > MAX_PER_FILE_BYTES:
                raise HTTPException(
                    status_code=400,
                    detail=f"File '{safe_name}' exceeds 2MB limit after decompression",
                )

            if total_size + info.file_size > MAX_ZIP_TOTAL_BYTES:
                raise HTTPException(
                    status_code=400,
                    detail="ZIP source files exceed the 5MB total limit",
                )

            if info.flag_bits & _ZIP_ENCRYPTED_FLAG:
                _add_skipped(
                    skipped_files,
                    f"{safe_name} (password protected)",
                )
                continue

            try:
                raw = _read_member(archive, info, MAX_PER_FILE_BYTES)
            except _UNREADABLE_MEMBER_ERRORS:
                _add_skipped(
                    skipped_files,
                    f"{safe_name} (could not be read)",
                )
                continue

            decompressed_size = len(raw)

            if decompressed_size > MAX_PER_FILE_BYTES:
                raise HTTPException(
                    status_code=400,
                    detail=f"File '{safe_name}' exceeds 2MB limit after decompression",
                )

            total_size += decompressed_size

            try:
                code = raw.decode("utf-8")
            except UnicodeDecodeError:
                _add_skipped(
                    skipped_files,
                    f"{safe_name} (not UTF-8 text)",
                )
                continue

            if not code.strip():
                _add_skipped(
                    skipped_files,
                    f"{safe_name} (empty file)",
                )
                continue

            try:
                analysis = full_analysis(
                    code,
                    SOURCE_EXTENSIONS[ext],
                )
            except Exception as exc:
                raise _map_analyze_exception(
                    "zip_analysis",
                    exc,
                    timeout_detail="ZIP project analysis timed out.",
                    generic_detail="Failed to analyze ZIP archive.",
                ) from exc

            if not isinstance(analysis, dict) or not isinstance(
                analysis.get("explanation"), dict
            ):
                logger.error(
                    "analyze_zip_invalid_response_shape result_type=%s",
                    type(analysis).__name__,
                )
                raise HTTPException(
                    status_code=500, detail="Failed to analyze ZIP archive."
                )

            language = analysis["explanation"]["language"]

            results.append(
                {
                    "filename": safe_name,
                    "language": language,
                    "size_bytes": len(raw),
                    "analysis": analysis,
                    "_deps": analysis.get("suggestions", {}).get("dependencies", []),
                    "_source": code,
                }
            )

    if not results:
        raise HTTPException(
            status_code=400,
            detail="ZIP file does not contain readable source files",
        )

    source_by_path = {
        str(item["filename"]): str(item.pop("_source")) for item in results
    }
    await _attach_zip_vulnerabilities(results)

    repository_compass = build_repository_compass(results, source_by_path)
    scores = [item["analysis"]["suggestions"]["overall_score"] for item in results]

    overall_score = round(sum(scores) / len(scores))

    elapsed_ms = (time.perf_counter() - t0) * 1000
    unique_dependencies = {
        (
            dependency["ecosystem"],
            dependency["name"],
            dependency["version"],
        ): dependency
        for dependency in dependencies
    }
    dependency_inventory = [
        unique_dependencies[key] for key in sorted(unique_dependencies)
    ]

    summary = (
        f"Analyzed {len(results)} file(s). "
        f"Skipped {len(skipped_files)} file(s). "
        f"Overall project score: {overall_score}/100."
    )

    return {
        "provider": "rule-based",
        "model": "qyverix-engine-v3",
        "file_count": len(results),
        "total_size_bytes": total_size,
        "overall_project_score": overall_score,
        "grade": _project_grade(overall_score),
        "summary": summary,
        "files": results,
        "repository_compass": repository_compass,
        "skipped_files": skipped_files,
        "dependencies": dependency_inventory,
        "cyclonedx_sbom": build_cyclonedx_sbom(dependency_inventory),
        "analysis_time_ms": round(elapsed_ms, 2),
    }
