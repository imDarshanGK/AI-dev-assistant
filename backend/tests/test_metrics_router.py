"""
Regression tests for backend/app/routers/metrics.py (#1274).

Complements test_health_metrics.py by focusing on the metrics router's exact
HTTP contract, auth-header parsing edge cases, precedence rules, OpenAPI
exclusion, and response propagation from render_metrics().
"""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402
from app.routers import metrics as metrics_router  # noqa: E402


def _make_router_client() -> TestClient:
    """Isolated FastAPI app mounting only the metrics router for unit tests."""
    test_app = FastAPI()
    test_app.include_router(metrics_router.router)
    return TestClient(test_app)


# ── Route contract ────────────────────────────────────────────────────────────
def test_metrics_route_excluded_from_openapi_schema():
    """/metrics is operational and must not appear in the user-facing schema."""
    client = TestClient(app)
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "/metrics" not in r.json().get("paths", {})


# ── Disabled precedence ───────────────────────────────────────────────────────
def test_metrics_disabled_returns_404_before_auth_check(monkeypatch):
    """METRICS_ENABLED=false must return 404 even when auth token is missing/wrong."""
    monkeypatch.setenv("METRICS_ENABLED", "false")
    monkeypatch.setenv("METRICS_AUTH_TOKEN", "s3cret")
    client = _make_router_client()

    r = client.get("/metrics", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 404
    assert r.json() == {"detail": "metrics disabled"}


# ── Auth header edge cases ────────────────────────────────────────────────────
def test_metrics_missing_or_non_bearer_header_returns_401(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setenv("METRICS_AUTH_TOKEN", "s3cret")
    client = _make_router_client()

    for headers in (
        {},
        {"Authorization": ""},
        {"Authorization": "Basic s3cret"},
        {"Authorization": "s3cret"},
    ):
        r = client.get("/metrics", headers=headers)
        assert r.status_code == 401
        assert r.json() == {"detail": "missing bearer token"}
        assert r.headers.get("www-authenticate") == "Bearer"


def test_metrics_wrong_or_blank_bearer_token_returns_401(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setenv("METRICS_AUTH_TOKEN", "s3cret")
    client = _make_router_client()

    for header_value in ("Bearer wrong", "Bearer    ", "Bearer s3cret-extra"):
        r = client.get("/metrics", headers={"Authorization": header_value})
        assert r.status_code == 401
        assert r.json() == {"detail": "invalid metrics token"}
        assert r.headers.get("www-authenticate") == "Bearer"


def test_metrics_bearer_scheme_is_case_insensitive_and_trims_whitespace(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setenv("METRICS_AUTH_TOKEN", "s3cret")
    client = _make_router_client()

    for header_value in ("bearer s3cret", "BEARER s3cret", "Bearer   s3cret  "):
        with patch.object(
            metrics_router,
            "render_metrics",
            return_value=(b"ok_metric 1\n", "text/plain; version=0.0.4; charset=utf-8"),
        ):
            r = client.get("/metrics", headers={"Authorization": header_value})
        assert r.status_code == 200
        assert r.content == b"ok_metric 1\n"
        assert r.headers["content-type"].startswith("text/plain")


def test_metrics_allows_requests_when_token_unset_or_empty(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.delenv("METRICS_AUTH_TOKEN", raising=False)
    client = _make_router_client()

    with patch.object(
        metrics_router,
        "render_metrics",
        return_value=(b"m 1\n", "text/plain; charset=utf-8"),
    ):
        r1 = client.get("/metrics")
        monkeypatch.setenv("METRICS_AUTH_TOKEN", "")
        r2 = client.get("/metrics", headers={"Authorization": "Bearer ignored"})

    assert r1.status_code == 200
    assert r2.status_code == 200


# ── Response propagation ──────────────────────────────────────────────────────
def test_metrics_propagates_payload_and_content_type_from_render_metrics(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.delenv("METRICS_AUTH_TOKEN", raising=False)
    client = _make_router_client()

    expected_payload = b"# HELP demo_metric Demo\ndemo_metric 42\n"
    expected_type = "text/plain; version=0.0.4; charset=utf-8"

    with patch.object(
        metrics_router, "render_metrics", return_value=(expected_payload, expected_type)
    ):
        r = client.get("/metrics")

    assert r.status_code == 200
    assert r.content == expected_payload
    assert r.headers["content-type"] == expected_type


# ── Lightweight integration test ──────────────────────────────────────────────
def test_metrics_integration_with_app_and_auth(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setenv("METRICS_AUTH_TOKEN", "integration-token")
    client = TestClient(app)

    r = client.get("/metrics", headers={"Authorization": "Bearer integration-token"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert "qyverixai_http_requests_total" in r.text
