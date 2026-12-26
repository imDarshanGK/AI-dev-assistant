"""Observability tests for the POST /debugging/ router."""

import logging

import pytest
from app import main as app_main
from app.routers import debugging as debugging_router
from fastapi.testclient import TestClient

client = TestClient(app_main.app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    app_main._request_counts.clear()
    yield
    app_main._request_counts.clear()


def test_debugging_logs_structured_completion_without_code(caplog):
    marker = "secret_debug_marker_xyz"
    code = f"def {marker}():\n    eval('1')\n"
    with caplog.at_level(logging.INFO, logger=debugging_router.logger.name):
        response = client.post("/debugging/", json={"code": code, "language": "python"})
    assert response.status_code == 200
    assert "debugging_completed" in caplog.text
    assert "language=Python" in caplog.text
    assert "duration_ms=" in caplog.text
    assert marker not in caplog.text


def test_debugging_logs_empty_code_rejection(caplog):
    with caplog.at_level(logging.WARNING, logger=debugging_router.logger.name):
                response = client.post("/debugging/", json={"code": "\x00"})
    assert response.status_code == 422
    assert "debugging_request_rejected reason=empty_code" in caplog.text


def test_debugging_logs_failure_without_code(monkeypatch, caplog):
    marker = "secret_failure_marker_abc"

    def boom(code, lang):
        raise RuntimeError("boom")

    monkeypatch.setattr(debugging_router, "run_bug_detection", boom)
    with caplog.at_level(logging.ERROR, logger=debugging_router.logger.name):
        response = client.post(
            "/debugging/",
            json={"code": f"x = '{marker}'", "language": "python"},
        )
    assert response.status_code == 500
    assert "debugging_failed" in caplog.text
    assert "language_hint=python" in caplog.text
    assert "duration_ms=" in caplog.text
    assert marker not in caplog.text
