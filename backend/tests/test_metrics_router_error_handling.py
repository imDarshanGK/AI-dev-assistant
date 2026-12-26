"""Error-handling and auth-boundary tests for the /metrics router."""

from __future__ import annotations

import os
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.main import app  # noqa: E402
from app.routers import metrics as metrics_router  # noqa: E402

client = TestClient(app)


def test_metrics_rejects_empty_bearer_token(monkeypatch):
    monkeypatch.setenv("METRICS_AUTH_TOKEN", "s3cret")
    r = client.get("/metrics", headers={"Authorization": "Bearer    "})
    assert r.status_code == 401
    assert r.json()["detail"] == "missing bearer token"
    assert r.headers.get("www-authenticate") == "Bearer"


def test_metrics_returns_504_on_timeout_without_leaking_details(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.delenv("METRICS_AUTH_TOKEN", raising=False)
    with patch.object(
        metrics_router,
        "render_metrics",
        side_effect=TimeoutError("internal host=10.0.0.5 timed out"),
    ):
        r = client.get("/metrics")

    assert r.status_code == 504
    assert r.json()["detail"] == "metrics collection timed out"
    assert "10.0.0.5" not in r.text


def test_metrics_returns_503_on_unexpected_error_without_leaking_details(monkeypatch):
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.delenv("METRICS_AUTH_TOKEN", raising=False)
    with patch.object(
        metrics_router,
        "render_metrics",
        side_effect=RuntimeError("db password=supersecret failed"),
    ):
        r = client.get("/metrics")

    assert r.status_code == 503
    assert r.json()["detail"] == "metrics temporarily unavailable"
    assert "supersecret" not in r.text
