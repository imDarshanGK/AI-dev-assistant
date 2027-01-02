"""
QyverixAI — Observability

Prometheus metrics definitions and the HTTP middleware that records them.

Design notes
------------
* The ``endpoint`` label is the *route template* (e.g. ``/share/{share_id}``),
  not the raw request path. Using the raw path would cause unbounded label
  cardinality once dynamic segments (IDs, slugs) appear, which is the most
  common Prometheus-in-production mistake.
* The ``/metrics`` endpoint itself is excluded from observation to avoid a
  feedback loop in the scrape interval.
* Multiprocess mode is supported when ``PROMETHEUS_MULTIPROC_DIR`` is set in
  the environment. This is the recommended setup when running uvicorn with
  ``--workers N > 1`` so that scrapes return aggregate values across workers.
* When ``METRICS_ENABLED=false`` the middleware short-circuits and no metrics
  are recorded. The ``/metrics`` route in ``routers/metrics.py`` honours the
  same flag and returns 404 in that case.
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import contextmanager
from typing import Awaitable, Callable, Iterator

from fastapi import Request, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)

# ── Configuration ─────────────────────────────────────────────────────────────
# Both flags are intentionally read at **request time** (not import time) so
# tests, hot-reloads, and operators can flip them without having to recreate
# the metric objects below. Recreating them would raise
# ``Duplicated timeseries in CollectorRegistry`` because they live on the
# module-global ``prometheus_client.REGISTRY``.


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def metrics_enabled() -> bool:
    return _bool_env("METRICS_ENABLED", True)


def metrics_auth_token() -> str | None:
    return os.getenv("METRICS_AUTH_TOKEN") or None


# Paths the middleware ignores entirely (the /metrics endpoint must not record
# itself; static files under /app are noisy and high-cardinality if used as
# labels). Health probes ARE recorded so we can alert on probe failures.
_EXCLUDED_PATH_PREFIXES: tuple[str, ...] = (
    "/metrics",
    "/app",
    "/favicon.ico",
)


_LATENCY_BUCKETS_SECONDS: tuple[float, ...] = (
    0.005,
    0.01,
    0.025,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
)
SUBSCRIBE_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_subscribe_operation_duration_seconds",
    "it keeps track of the time taken by subscribe and unsubscribe operation",
    labelnames=("operation", "result"),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

REQUESTS_TOTAL = Counter(
    "qyverixai_http_requests_total",
    "Total number of HTTP requests processed, labelled by method, endpoint and status code.",
    labelnames=("method", "endpoint", "status_code"),
)

REQUEST_LATENCY_SECONDS = Histogram(
    "qyverixai_http_request_duration_seconds",
    "Latency of HTTP requests in seconds, labelled by method and endpoint.",
    labelnames=("method", "endpoint"),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

REQUESTS_IN_PROGRESS = Gauge(
    "qyverixai_http_requests_in_progress",
    "Number of HTTP requests currently being processed, labelled by method and endpoint.",
    labelnames=("method", "endpoint"),
)

REQUEST_EXCEPTIONS_TOTAL = Counter(
    "qyverixai_http_request_exceptions_total",
    "Total number of unhandled exceptions raised while processing requests.",
    labelnames=("method", "endpoint", "exception_type"),
)

APP_INFO = Gauge(
    "qyverixai_app_info",
    "Static information about the running application (always 1).",
    labelnames=("version", "ai_provider"),
)

ERROR_TRACKING_INIT_TOTAL = Counter(
    "qyverixai_error_tracking_init_total",
    "Total number of Sentry error-tracking initialisation attempts, labelled by outcome.",
    labelnames=("outcome",),
)

ERROR_TRACKING_RATE_CLAMPS_TOTAL = Counter(
    "qyverixai_error_tracking_rate_clamps_total",
    "Total number of times Sentry traces_sample_rate was clamped to [0.0, 1.0].",
    labelnames=("bound",),
)

EMAIL_SENT_TOTAL = Counter(
    "qyverixai_email_sent_total",
    "Total number of emails sent, labelled by type and status.",
    labelnames=("type", "status"),
)

EMAIL_SEND_DURATION_SECONDS = Histogram(
    "qyverixai_email_send_duration_seconds",
    "Latency of email delivery in seconds, labelled by type.",
    labelnames=("type",),
)

DB_OPERATIONS_TOTAL = Counter(
    "qyverixai_db_operations_total",
    "Total number of database operations executed, labelled by operation and status.",
    labelnames=("operation", "status"),
)

DB_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_db_operation_duration_seconds",
    "Latency of database operations in seconds, labelled by operation.",
    labelnames=("operation",),
)

CACHE_OPERATIONS_TOTAL = Counter(
    "qyverixai_cache_operations_total",
    "Total number of cache operations executed, labelled by operation, backend, and outcome.",
    labelnames=("operation", "backend", "outcome"),
)

CACHE_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_cache_operation_duration_seconds",
    "Latency of cache operations in seconds, labelled by operation and backend.",
    labelnames=("operation", "backend"),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

CACHE_EVICTIONS_TOTAL = Counter(
    "qyverixai_cache_evictions_total",
    "Total number of entries evicted from the in-memory LRU cache.",
)

CODE_ASSISTANT_OPERATIONS_TOTAL = Counter(
    "qyverixai_code_assistant_operations_total",
    "Total number of code assistant operations executed, labelled by operation and status.",
    labelnames=("operation", "status"),
)

CODE_ASSISTANT_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_code_assistant_operation_duration_seconds",
    "Latency of code assistant operations in seconds, labelled by operation.",
    labelnames=("operation",),
)

AST_ANALYSES_TOTAL = Counter(
    "qyverixai_ast_analyses_total",
    "Total number of Python AST analyzer executions, labelled by entrypoint and outcome.",
    labelnames=("entrypoint", "outcome"),
)

AST_ANALYSIS_DURATION_SECONDS = Histogram(
    "qyverixai_ast_analysis_duration_seconds",
    "Latency of Python AST analyzer executions in seconds, labelled by entrypoint.",
    labelnames=("entrypoint",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

AUDIT_OPERATIONS_TOTAL = Counter(
    "qyverixai_audit_operations_total",
    "Total number of audit service operations executed, labelled by operation and status.",
    labelnames=("operation", "status"),
)

AUDIT_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_audit_operation_duration_seconds",
    "Latency of audit service operations in seconds, labelled by operation.",
    labelnames=("operation",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

ADMIN_OPERATIONS_TOTAL = Counter(
    "qyverixai_admin_operations_total",
    "Total number of admin router operations, labelled by operation and result.",
    labelnames=("operation", "result"),
)

ADMIN_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_admin_operation_duration_seconds",
    "Latency of admin router operations in seconds, labelled by operation.",
    labelnames=("operation",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

ANALYZE_CACHE_REQUESTS_TOTAL = Counter(
    "qyverixai_analyze_cache_requests_total",
    "Total number of POST /analyze/ requests, labelled by mode and cache outcome.",
    labelnames=("mode", "outcome"),
)

ANALYZE_UNCACHED_DURATION_SECONDS = Histogram(
    "qyverixai_analyze_uncached_duration_seconds",
    "Duration of uncached POST /analyze/ runs in seconds, labelled by mode.",
    labelnames=("mode",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

SUGGESTIONS_PER_RESPONSE = Histogram(
    "qyverixai_suggestions_per_response",
    "Number of rule-based improvement suggestions generated per successful response.",
    buckets=(0, 1, 2, 3, 5, 8, 13, 20),
)

ANALYZE_REQUEST_DURATION_SECONDS = Histogram(
    "qyverixai_analyze_request_duration_seconds",
    (
        "Request latency of core analysis endpoints in seconds, labelled by "
        "endpoint, cache_status, and outcome."
    ),
    labelnames=("endpoint", "cache_status", "outcome"),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

# Canonical low-cardinality route labels for core analysis endpoints.
ENDPOINT_ANALYZE = "/analyze/"
ENDPOINT_ANALYZE_STREAM = "/analyze/stream"
ENDPOINT_ANALYZE_ZIP = "/analyze/zip/"
ENDPOINT_EXPLANATION = "/explanation/"
ENDPOINT_DEBUGGING = "/debugging/"
ENDPOINT_SUGGESTIONS = "/suggestions/"

COLLABORATION_ACTIVE_CONNECTIONS = Gauge(
    "qyverixai_collaboration_active_connections",
    "Current number of connected collaboration WebSockets.",
    multiprocess_mode="livesum",
)
COLLABORATION_ACTIVE_ROOMS = Gauge(
    "qyverixai_collaboration_active_rooms",
    "Current number of collaboration rooms with connected clients.",
    multiprocess_mode="livesum",
)
PRESENCE_BROADCAST_DURATION_SECONDS = Histogram(
    "qyverixai_collaboration_presence_broadcast_duration_seconds",
    "Time to build and broadcast a presence update, including stale client cleanup.",
    buckets=_LATENCY_BUCKETS_SECONDS,
)
PRESENCE_SEND_FAILURES_TOTAL = Counter(
    "qyverixai_collaboration_presence_send_failures_total",
    "Failed presence update deliveries to individual WebSockets.",
)

SHARE_OPERATIONS_TOTAL = Counter(
    "qyverixai_share_operations_total",
    "Total number of share router operations, labelled by operation and result.",
    labelnames=("operation", "result"),
)

SHARE_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_share_operation_duration_seconds",
    "Latency of share router operations in seconds, labelled by operation.",
    labelnames=("operation",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

AST_ANALYZER_OPERATIONS_TOTAL = Counter(
    "qyverixai_ast_analyzer_operations_total",
    "Total number of AST analyzer operations executed, labelled by operation and status.",
    labelnames=("operation", "status"),
)

AST_ANALYZER_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_ast_analyzer_operation_duration_seconds",
    "Latency of AST analyzer operations in seconds, labelled by operation.",
    labelnames=("operation",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

SUBSCRIBE_ATTEMPTS_TOTAL = Counter(
    "qyverixai_subscribe_attempts_total",
    "Total number of subscription attempts, labelled by result.",
    labelnames=("result",),
)

UNSUBSCRIBE_POST_ATTEMPTS_TOTAL = Counter(
    "qyverixai_unsubscribe_post_attempts_total",
    "Total number of POST unsubscribe attempts, labelled by result.",
    labelnames=("result",),
)

UNSUBSCRIBE_GET_ATTEMPTS_TOTAL = Counter(
    "qyverixai_unsubscribe_get_attempts_total",
    "Total number of GET unsubscribe attempts, labelled by result.",
    labelnames=("result",),
)

USER_DATA_PURGE_ATTEMPTS_TOTAL = Counter(
    "qyverixai_user_data_purge_attempts_total",
    "Total number of self-service account/data purge attempts, labelled by result.",
    labelnames=("result",),
)

USER_DATA_HISTORY_OPERATIONS_TOTAL = Counter(
    "qyverixai_user_data_history_operations_total",
    "Total number of history record operations via the user data router, labelled by operation and result.",
    labelnames=("operation", "result"),
)

HISTORY_OPERATIONS_TOTAL = Counter(
    "qyverixai_history_operations_total",
    "Total number of history router operations, labelled by operation and result.",
    labelnames=("operation", "result"),
)

HISTORY_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_history_operation_duration_seconds",
    "Latency of history router operations in seconds, labelled by operation.",
    labelnames=("operation",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

USER_DATA_FAVORITE_OPERATIONS_TOTAL = Counter(
    "qyverixai_user_data_favorite_operations_total",
    "Total number of favorite record operations via the user data router, labelled by operation and result.",
    labelnames=("operation", "result"),
)

USER_DATA_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_user_data_operation_duration_seconds",
    "Latency of user data router operations in seconds, labelled by resource and operation.",
    labelnames=("resource", "operation"),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

AUTH_OPERATIONS_TOTAL = Counter(
    "qyverixai_auth_operations_total",
    "Total number of authentication operations executed, labelled by operation and result.",
    labelnames=("operation", "result"),
)

AUTH_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_auth_operation_duration_seconds",
    "Latency of authentication endpoint operations in seconds, labelled by operation.",
    labelnames=("operation",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

AI_PROVIDER_REQUESTS_TOTAL = Counter(
    "qyverixai_ai_provider_requests_total",
    "Total number of AI provider LLM requests processed, labelled by provider and status.",
    labelnames=("provider", "status"),
)

AI_PROVIDER_REQUEST_DURATION_SECONDS = Histogram(
    "qyverixai_ai_provider_request_duration_seconds",
    "Latency of AI provider LLM requests in seconds, labelled by provider.",
    labelnames=("provider",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

LLM_PROVIDER_REQUEST_DURATION_SECONDS = Histogram(
    "qyverixai_llm_provider_request_duration_seconds",
    "Duration of individual LLM provider HTTP attempts in seconds.",
    labelnames=("provider",),
    buckets=(0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 15.0, 20.0, 30.0, 60.0, 120.0),
)


@contextmanager
def observe_llm_provider_latency(provider: str) -> Iterator[None]:
    """Record provider request duration, including failed attempts."""
    if not metrics_enabled():
        yield
        return

    started = time.perf_counter()
    try:
        yield
    finally:
        LLM_PROVIDER_REQUEST_DURATION_SECONDS.labels(provider=provider).observe(
            time.perf_counter() - started
        )


LLM_PROVIDER_RETRIES_TOTAL = Counter(
    "qyverixai_llm_provider_retries_total",
    "Total number of LLM provider call retries, labelled by provider and failure type.",
    labelnames=("provider", "failure_type"),
)

LLM_ANALYSIS_OPERATIONS_TOTAL = Counter(
    "qyverixai_llm_analysis_operations_total",
    "Total number of LLM analysis service operations executed, labelled by operation and status.",
    labelnames=("operation", "status"),
)

LLM_ANALYSIS_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_llm_analysis_operation_duration_seconds",
    "Latency of LLM analysis service operations in seconds, labelled by operation.",
    labelnames=("operation",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

LLM_ANALYSIS_RETRIES_TOTAL = Counter(
    "qyverixai_llm_analysis_retries_total",
    "Total number of LLM structured analysis retries, labelled by operation.",
    labelnames=("operation",),
)

CHAT_OPERATIONS_TOTAL = Counter(
    "qyverixai_chat_operations_total",
    "Total number of chat router requests, labelled by endpoint, mode, and outcome.",
    labelnames=("endpoint", "mode", "outcome"),
)

CHAT_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_chat_operation_duration_seconds",
    "Latency of chat router operations in seconds, labelled by endpoint and mode.",
    labelnames=("endpoint", "mode"),
    buckets=_LATENCY_BUCKETS_SECONDS,
)


def initialise_app_info(version: str, ai_provider: str) -> None:
    """Set the app_info gauge once at startup so dashboards can display it."""
    APP_INFO.labels(version=version, ai_provider=ai_provider).set(1)


def record_analyze_request_latency(
    endpoint: str,
    duration_seconds: float,
    *,
    cache_status: str = "bypass",
    outcome: str = "success",
) -> None:
    """Record bucketed request latency for a core analysis endpoint call."""
    if not metrics_enabled():
        return
    ANALYZE_REQUEST_DURATION_SECONDS.labels(
        endpoint=endpoint,
        cache_status=cache_status,
        outcome=outcome,
    ).observe(max(0.0, duration_seconds))


@contextmanager
def observe_analyze_latency(
    endpoint: str,
    *,
    cache_status: str = "bypass",
    initial_outcome: str = "success",
) -> Iterator[dict[str, str]]:
    """Measure and export bucketed request latency for an analysis endpoint."""
    state = {"cache_status": cache_status, "outcome": initial_outcome}
    if not metrics_enabled():
        yield state
        return

    start_time = time.perf_counter()
    try:
        yield state
    except Exception:
        state["outcome"] = "error"
        raise
    finally:
        record_analyze_request_latency(
            endpoint,
            time.perf_counter() - start_time,
            cache_status=state["cache_status"],
            outcome=state["outcome"],
        )


# ── Endpoint label resolution ────────────────────────────────────────────────
def _endpoint_label(request: Request) -> str:
    """Return the route template (low cardinality) rather than the raw path.

    After routing, Starlette stores the matched route on ``request.scope``.
    If no route matched (404, or middleware fired before routing) we fall back
    to a constant so cardinality stays bounded.
    """
    route = request.scope.get("route")
    if route is not None:
        path_template = getattr(route, "path", None)
        if isinstance(path_template, str) and path_template:
            return path_template
    # Static mounts and 404s collapse into a single label value.
    return "unmatched"


def _should_skip(path: str) -> bool:
    return any(
        path == prefix or path.startswith(prefix + "/")
        for prefix in _EXCLUDED_PATH_PREFIXES
    )


# ── Middleware ────────────────────────────────────────────────────────────────
async def prometheus_metrics_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """ASGI HTTP middleware that records Prometheus metrics for each request.

    When ``METRICS_ENABLED`` is false the middleware behaves as a no-op pass-
    through so the application incurs zero meaningful overhead.
    """
    if not metrics_enabled():
        return await call_next(request)

    path = request.url.path
    if _should_skip(path):
        return await call_next(request)

    method = request.method
    start = time.perf_counter()

    in_progress_label = "in_flight"
    REQUESTS_IN_PROGRESS.labels(method=method, endpoint=in_progress_label).inc()

    try:
        response = await call_next(request)
    except Exception as exc:
        endpoint = _endpoint_label(request)
        REQUEST_EXCEPTIONS_TOTAL.labels(
            method=method,
            endpoint=endpoint,
            exception_type=type(exc).__name__,
        ).inc()
        REQUESTS_TOTAL.labels(method=method, endpoint=endpoint, status_code="500").inc()
        REQUEST_LATENCY_SECONDS.labels(method=method, endpoint=endpoint).observe(
            time.perf_counter() - start
        )
        raise
    finally:
        REQUESTS_IN_PROGRESS.labels(method=method, endpoint=in_progress_label).dec()

    endpoint = _endpoint_label(request)
    elapsed = time.perf_counter() - start
    REQUEST_LATENCY_SECONDS.labels(method=method, endpoint=endpoint).observe(elapsed)
    REQUESTS_TOTAL.labels(
        method=method,
        endpoint=endpoint,
        status_code=str(response.status_code),
    ).inc()
    return response


# ── Scrape endpoint helpers ──────────────────────────────────────────────────
def render_metrics() -> tuple[bytes, str]:
    """Return the metrics body and content-type for the /metrics endpoint.

    Honours ``PROMETHEUS_MULTIPROC_DIR`` for multi-worker deployments. When the
    variable is set, a fresh registry is built per scrape and populated with
    the aggregated counter/gauge files from each worker.
    """
    multiproc_dir = os.getenv("PROMETHEUS_MULTIPROC_DIR")
    if multiproc_dir:
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        payload = generate_latest(registry)
    else:
        payload = generate_latest()
    return payload, CONTENT_TYPE_LATEST


DIGEST_JOBS_TOTAL = Counter(
    "qyverixai_digest_jobs_total",
    "Total number of weekly digest jobs triggered, labelled by result.",
    labelnames=("result",),
)

DIGEST_EMAILS_SENT_TOTAL = Counter(
    "qyverixai_digest_emails_sent_total",
    "Total number of digest emails sent successfully.",
    labelnames=(),
)

DIGEST_EMAILS_FAILED_TOTAL = Counter(
    "qyverixai_digest_emails_failed_total",
    "Total number of digest email delivery failures.",
    labelnames=(),
)

DIGEST_JOB_DURATION_SECONDS = Histogram(
    "qyverixai_digest_job_duration_seconds",
    "Duration of the weekly digest job in seconds.",
    buckets=_LATENCY_BUCKETS_SECONDS,
)

DIGEST_LAST_RUN_TIMESTAMP = Gauge(
    "qyverixai_digest_last_run_timestamp_seconds",
    "Unix timestamp of the last weekly digest job run.",
    labelnames=(),
)

ERASE_JOBS_TOTAL = Counter(
    "qyverixai_erase_jobs_total",
    "Total number of account erasure jobs triggered, labelled by result.",
    labelnames=("result",),
)

ERASE_JOB_DURATION_SECONDS = Histogram(
    "qyverixai_erase_job_duration_seconds",
    "Duration of the account erasure job in seconds.",
    buckets=_LATENCY_BUCKETS_SECONDS,
)

ERASE_LAST_RUN_TIMESTAMP = Gauge(
    "qyverixai_erase_last_run_timestamp_seconds",
    "Unix timestamp of the last account erasure job run.",
    labelnames=(),
)


UPLOAD_CONFIG_OPERATIONS_TOTAL = Counter(
    "qyverixai_upload_config_operations_total",
    "Upload configuration operations by operation and outcome.",
    labelnames=("operation", "outcome"),
)

UPLOAD_CONFIG_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_upload_config_operation_duration_seconds",
    "Duration of upload configuration operations in seconds.",
    labelnames=("operation", "outcome"),
    buckets=_LATENCY_BUCKETS_SECONDS,
)


@contextmanager
def observe_upload_config_operation(
    operation: str,
    logger: logging.Logger,
) -> Iterator[Callable[[str], None]]:
    """Record upload operation duration and outcome."""
    started = time.perf_counter()
    outcome = "success"

    def reject(reason: str) -> None:
        nonlocal outcome
        outcome = reason

    try:
        yield reject
    except Exception:
        if outcome == "success":
            outcome = "error"
        raise
    finally:
        elapsed = time.perf_counter() - started

        if metrics_enabled():
            UPLOAD_CONFIG_OPERATIONS_TOTAL.labels(
                operation=operation, outcome=outcome
            ).inc()
            UPLOAD_CONFIG_OPERATION_DURATION_SECONDS.labels(
                operation=operation, outcome=outcome
            ).observe(elapsed)

        log = logger.warning if outcome == "error" else logger.debug
        log(
            "event=upload_config_operation operation=%s outcome=%s duration_ms=%.3f",
            operation,
            outcome,
            elapsed * 1000,
            extra={
                "status": outcome,
                "duration_ms": round(elapsed * 1000, 3),
            },
        )


UPLOAD_FILE_VALIDATIONS_TOTAL = Counter(
    "qyverixai_upload_file_validations_total",
    "Total number of file upload validation requests processed, labelled by outcome.",
    labelnames=("outcome",),
)

UPLOAD_FILE_VALIDATION_DURATION_SECONDS = Histogram(
    "qyverixai_upload_file_validation_duration_seconds",
    "Duration of file upload validation requests in seconds, labelled by outcome.",
    labelnames=("outcome",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

UPLOAD_FILE_SIZE_BYTES = Histogram(
    "qyverixai_upload_file_size_bytes",
    "Size in bytes of uploaded files submitted for validation.",
    buckets=(1024, 10240, 102400, 524288, 1048576, 5242880, 10485760),
)

FILE_VALIDATOR_OPERATIONS_TOTAL = Counter(
    "qyverixai_file_validator_operations_total",
    "Total number of file validator service operations, labelled by operation and outcome.",
    labelnames=("operation", "outcome"),
)

FILE_VALIDATOR_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_file_validator_operation_duration_seconds",
    "Latency of file validator service operations in seconds, labelled by operation.",
    labelnames=("operation",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

HEALTH_CHECK_OPERATIONS_TOTAL = Counter(
    "qyverixai_health_check_operations_total",
    "Total number of health router probe checks, labelled by probe and status.",
    labelnames=("probe", "status"),
)

HEALTH_CHECK_DURATION_SECONDS = Histogram(
    "qyverixai_health_check_duration_seconds",
    "Latency of health router probe checks in seconds, labelled by probe.",
    labelnames=("probe",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)

LINE_UTILS_OPERATIONS_TOTAL = Counter(
    "qyverixai_line_utils_operations_total",
    "Total number of line utils service operations executed, labelled by operation and status.",
    labelnames=("operation", "status"),
)

LINE_UTILS_OPERATION_DURATION_SECONDS = Histogram(
    "qyverixai_line_utils_operation_duration_seconds",
    "Latency of line utils service operations in seconds, labelled by operation.",
    labelnames=("operation",),
    buckets=_LATENCY_BUCKETS_SECONDS,
)
