"""Focused error-handling tests for the error tracking service (#1321)."""

import sys
import types
from unittest.mock import MagicMock, patch

import pytest
from app.services.error_tracking import _classify_init_error, init_error_tracking


@pytest.mark.parametrize(
    ("exc", "expected_reason"),
    [
        (ImportError("missing sentry_sdk"), "sdk_unavailable"),
        (ModuleNotFoundError("no module sentry_sdk"), "sdk_unavailable"),
        (TimeoutError("timed out"), "timeout"),
        (ValueError("bad option"), "invalid_config"),
        (ConnectionError("refused"), "provider_unreachable"),
        (OSError("network down"), "provider_unreachable"),
        (RuntimeError("boom"), "unexpected_error"),
    ],
)
def test_classify_init_error(exc, expected_reason):
    assert _classify_init_error(exc) == expected_reason


@pytest.mark.parametrize(
    ("exc", "expected_reason"),
    [
        (TimeoutError("secret-token-timeout"), "timeout"),
        (ValueError("secret-dsn-invalid"), "invalid_config"),
        (ConnectionError("internal-host-unreachable"), "provider_unreachable"),
        (RuntimeError("internal-stack-secret"), "unexpected_error"),
    ],
)
def test_init_error_tracking_logs_reason_without_leaking_detail(
    caplog, exc, expected_reason
):
    fake_sentry = types.SimpleNamespace(init=MagicMock(side_effect=exc))
    with (
        patch("app.services.error_tracking.settings") as mock_settings,
        patch.dict(sys.modules, {"sentry_sdk": fake_sentry}),
    ):
        mock_settings.sentry_dsn = "https://examplePublicKey@o0.ingest.sentry.io/0"
        mock_settings.sentry_traces_sample_rate = 0.5

        with caplog.at_level("WARNING", logger="ai_assistant.api"):
            result = init_error_tracking()

    assert result is False
    assert f"reason={expected_reason}" in caplog.text
    assert f"error_type={type(exc).__name__}" in caplog.text
    assert str(exc) not in caplog.text
