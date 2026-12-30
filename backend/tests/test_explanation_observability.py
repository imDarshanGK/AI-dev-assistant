"""Observability tests for the POST /explanation/ router."""

import logging

import pytest
from app import main as app_main
from app.routers import explanation as explanation_router
from fastapi.testclient import TestClient

client = TestClient(app_main.app, raise_server_exceptions=False)

FAKE_RESULT = {
    "language": "Python",
    "summary": "Defines a helper function.",
    "key_points": [],
    "line_count": 2,
    "function_count": 1,
    "class_count": 0,
    "cyclomatic_complexity": 1,
    "complexity": "low",
    "complexity_risk": "low",
}


@pytest.fixture(autouse=True)
def _reset_rate_limit():
    app_main._request_counts.clear()
    yield
    app_main._request_counts.clear()


def test_explanation_logs_structured_completion_without_code(monkeypatch, caplog):
    marker = "secret_explain_marker_xyz"
    code = f"def {marker}():\n    return 1\n"

    def fake_detect(code, hint):
        return "Python"

    def fake_explain(code, lang):
        return dict(FAKE_RESULT)

    monkeypatch.setattr(explanation_router, "detect_language", fake_detect)
    monkeypatch.setattr(explanation_router, "run_explanation", fake_explain)

    with caplog.at_level(logging.INFO, logger=explanation_router.logger.name):
        response = client.post(
            "/explanation/", json={"code": code, "language": "python"}
        )

    assert response.status_code == 200
    assert response.json()["language"] == "Python"
    assert "explanation_completed" in caplog.text
    assert "language=Python" in caplog.text
    assert f"code_length={len(code.strip())}" in caplog.text
    assert "duration_ms=" in caplog.text
    assert marker not in caplog.text


@pytest.mark.parametrize("code", ["", "   ", "\n\t  "])
def test_explanation_rejects_blank_code(code: str) -> None:
    """Reject blank code during request validation."""
    response = client.post("/explanation/", json={"code": code})

    assert response.status_code == 422
    errors = response.json()["detail"]
    assert any(error["loc"] == ["body", "code"] for error in errors)


def test_explanation_logs_rejection_after_sanitization(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Log code that becomes empty during router sanitization."""
    with caplog.at_level(logging.WARNING, logger=explanation_router.logger.name):
        response = client.post("/explanation/", json={"code": "\x00"})

    assert response.status_code == 422
    assert response.json() == {"detail": "code must not be empty"}
    assert "explanation_request_rejected reason=empty_code" in caplog.text


def test_explanation_logs_timeout_without_code(monkeypatch, caplog):
    marker = "secret_timeout_marker_xyz"

    def boom(code, lang):
        raise TimeoutError("EXPLAIN_TIMEOUT")

    monkeypatch.setattr(explanation_router, "run_explanation", boom)
    with caplog.at_level(logging.ERROR, logger=explanation_router.logger.name):
        response = client.post(
            "/explanation/",
            json={"code": f"x = '{marker}'", "language": "python"},
        )

    assert response.status_code == 504
    assert response.json() == {"detail": "Explanation analysis timed out."}
    assert "explanation_timed_out" in caplog.text
    assert "language_hint=python" in caplog.text
    assert "code_length=" in caplog.text
    assert "duration_ms=" in caplog.text
    assert marker not in caplog.text


def test_explanation_logs_failure_without_code(monkeypatch, caplog):
    marker = "secret_failure_marker_abc"

    def boom(code, lang):
        raise RuntimeError("boom")

    monkeypatch.setattr(explanation_router, "run_explanation", boom)
    with caplog.at_level(logging.ERROR, logger=explanation_router.logger.name):
        response = client.post(
            "/explanation/",
            json={"code": f"x = '{marker}'", "language": "python"},
        )

    assert response.status_code == 500
    assert response.json() == {"detail": "Failed to generate code explanation."}
    assert "explanation_failed" in caplog.text
    assert "language_hint=python" in caplog.text
    assert "code_length=" in caplog.text
    assert "duration_ms=" in caplog.text
    assert marker not in caplog.text
