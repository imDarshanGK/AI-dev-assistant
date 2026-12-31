"""
Unit tests for backend/app/services/ai_provider.py

Tests cover:
- call_llm() with mocked OpenAI, Groq, and Ollama responses
- Response parsing and content normalization
- Fallback behavior when LLM is disabled or API key is missing
- Timeout and network error handling
- Invalid/malformed payload handling
- is_enabled() logic

No real API calls are made — fully offline using unittest.mock.
Run: cd backend && pytest tests/test_ai_provider.py -v
"""

import importlib
import os
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest


def _make_llm_response(text: str) -> MagicMock:
    """Return a fake httpx.Response with an OpenAI-compatible JSON body."""
    resp = MagicMock()
    resp.json.return_value = {
        "choices": [{"message": {"role": "assistant", "content": text}}]
    }
    resp.raise_for_status = MagicMock()  # no-op — success case
    return resp


def _make_error_response(status_code: int = 500) -> MagicMock:
    """Return a fake httpx.Response whose raise_for_status() raises."""
    resp = MagicMock()
    resp.status_code = status_code

    mock_response = MagicMock()
    mock_response.status_code = status_code

    resp.raise_for_status.side_effect = httpx.HTTPStatusError(
        message=f"HTTP {status_code}",
        request=MagicMock(),
        response=mock_response,
    )
    return resp


def _patch_httpx(mock_response: MagicMock):
    """Context-manager that patches httpx.AsyncClient with a fake response."""
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_response)

    patcher = patch("app.services.ai_provider.httpx.AsyncClient")
    mock_cls = patcher.start()
    mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
    return patcher, mock_client


def _reload_module(env: dict):
    """Reload ai_provider so module-level env vars are re-evaluated."""
    with patch.dict(os.environ, env, clear=False):
        import app.services.ai_provider as mod

        importlib.reload(mod)
        return mod


@pytest.fixture()
def enabled_env():
    """Env vars that enable the LLM provider."""
    return {
        "LLM_ENABLED": "true",
        "LLM_API_KEY": "sk-test-key",
        "LLM_BASE_URL": "https://api.openai.com/v1",
        "LLM_MODEL": "gpt-4o-mini",
        "LLM_TIMEOUT_SECONDS": "30",
    }


@pytest.fixture()
def groq_env():
    """Env vars simulating a Groq provider."""
    return {
        "LLM_ENABLED": "true",
        "LLM_API_KEY": "gsk_groq_fake_key",
        "LLM_BASE_URL": "https://api.groq.com/openai/v1",
        "LLM_MODEL": "llama3-8b-8192",
        "LLM_TIMEOUT_SECONDS": "30",
    }


@pytest.fixture()
def ollama_env():
    """Env vars simulating a local Ollama provider."""
    return {
        "LLM_ENABLED": "true",
        "LLM_API_KEY": "ollama",
        "LLM_BASE_URL": "http://localhost:11434/v1",
        "LLM_MODEL": "mistral",
        "LLM_TIMEOUT_SECONDS": "60",
    }


class TestIsEnabled:

    def test_true_when_enabled_and_key_present(self, enabled_env):
        mod = _reload_module(enabled_env)
        assert mod.is_enabled() is True

    def test_false_when_llm_disabled(self, enabled_env):
        mod = _reload_module({**enabled_env, "LLM_ENABLED": "false"})
        assert mod.is_enabled() is False

    def test_false_when_api_key_empty(self, enabled_env):
        mod = _reload_module({**enabled_env, "LLM_API_KEY": ""})
        assert mod.is_enabled() is False

    def test_false_when_both_missing(self):
        mod = _reload_module({"LLM_ENABLED": "false", "LLM_API_KEY": ""})
        assert mod.is_enabled() is False


class TestCallLlmFallback:

    @pytest.mark.asyncio
    async def test_returns_none_when_disabled(self, enabled_env):
        mod = _reload_module({**enabled_env, "LLM_ENABLED": "false"})
        result = await mod.call_llm("system", "user")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_when_api_key_missing(self, enabled_env):
        mod = _reload_module({**enabled_env, "LLM_API_KEY": ""})
        result = await mod.call_llm("system", "user")
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_when_both_disabled_and_no_key(self):
        mod = _reload_module({"LLM_ENABLED": "false", "LLM_API_KEY": ""})
        result = await mod.call_llm("system", "user")
        assert result is None


class TestCallLlmSuccess:

    @pytest.mark.asyncio
    async def test_openai_returns_stripped_content(self, enabled_env):
        mod = _reload_module(enabled_env)
        patcher, _ = _patch_httpx(_make_llm_response("  Hello from OpenAI!  "))
        try:
            result = await mod.call_llm("You are helpful.", "Explain loops.")
        finally:
            patcher.stop()
        assert result == "Hello from OpenAI!"

    @pytest.mark.asyncio
    async def test_groq_returns_correct_content(self, groq_env):
        mod = _reload_module(groq_env)
        patcher, _ = _patch_httpx(_make_llm_response("Groq LLaMA response here."))
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result == "Groq LLaMA response here."

    @pytest.mark.asyncio
    async def test_ollama_returns_correct_content(self, ollama_env):
        mod = _reload_module(ollama_env)
        patcher, _ = _patch_httpx(_make_llm_response("Ollama Mistral response."))
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result == "Ollama Mistral response."

    @pytest.mark.asyncio
    async def test_multiline_response_preserved(self, enabled_env):
        mod = _reload_module(enabled_env)
        multiline = "Line one.\nLine two.\nLine three."
        patcher, _ = _patch_httpx(_make_llm_response(multiline))
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result == multiline

    @pytest.mark.asyncio
    async def test_whitespace_only_response_stripped_to_empty(self, enabled_env):
        mod = _reload_module(enabled_env)
        patcher, _ = _patch_httpx(_make_llm_response("   \n  "))
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result == ""


class TestCallLlmPayload:

    @pytest.mark.asyncio
    async def test_sends_correct_model_and_messages(self, enabled_env):
        mod = _reload_module(enabled_env)
        patcher, mock_client = _patch_httpx(_make_llm_response("ok"))
        try:
            await mod.call_llm("be helpful", "what is python?")
        finally:
            patcher.stop()

        _, kwargs = mock_client.post.call_args
        payload = kwargs["json"]
        assert payload["model"] == "gpt-4o-mini"
        assert payload["temperature"] == 0.2
        assert payload["max_tokens"] == 1024
        assert payload["messages"][0] == {"role": "system", "content": "be helpful"}
        assert payload["messages"][1] == {"role": "user", "content": "what is python?"}

    @pytest.mark.asyncio
    async def test_sends_correct_auth_header(self, enabled_env):
        mod = _reload_module(enabled_env)
        patcher, mock_client = _patch_httpx(_make_llm_response("ok"))
        try:
            await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()

        _, kwargs = mock_client.post.call_args
        assert kwargs["headers"]["Authorization"] == "Bearer sk-test-key"
        assert kwargs["headers"]["Content-Type"] == "application/json"

    @pytest.mark.asyncio
    async def test_calls_correct_openai_endpoint(self, enabled_env):
        mod = _reload_module(enabled_env)
        patcher, mock_client = _patch_httpx(_make_llm_response("ok"))
        try:
            await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()

        url_called = mock_client.post.call_args[0][0]
        assert url_called == "https://api.openai.com/v1/chat/completions"

    @pytest.mark.asyncio
    async def test_calls_correct_groq_endpoint(self, groq_env):
        mod = _reload_module(groq_env)
        patcher, mock_client = _patch_httpx(_make_llm_response("ok"))
        try:
            await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()

        url_called = mock_client.post.call_args[0][0]
        assert url_called == "https://api.groq.com/openai/v1/chat/completions"

    @pytest.mark.asyncio
    async def test_calls_correct_ollama_endpoint(self, ollama_env):
        mod = _reload_module(ollama_env)
        patcher, mock_client = _patch_httpx(_make_llm_response("ok"))
        try:
            await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()

        url_called = mock_client.post.call_args[0][0]
        assert url_called == "http://localhost:11434/v1/chat/completions"


class TestCallLlmErrors:

    @pytest.mark.asyncio
    async def test_returns_none_on_500_error(self, enabled_env):
        mod = _reload_module(enabled_env)
        patcher, _ = _patch_httpx(_make_error_response(500))
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_401_unauthorized(self, enabled_env):
        mod = _reload_module(enabled_env)
        patcher, _ = _patch_httpx(_make_error_response(401))
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_429_rate_limit(self, enabled_env):
        mod = _reload_module(enabled_env)
        patcher, _ = _patch_httpx(_make_error_response(429))
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result is None
        
    @pytest.mark.asyncio
    async def test_retries_once_on_429_rate_limit(self, enabled_env):
        mod = _reload_module({
            **enabled_env,
            "LLM_MAX_RETRIES": "1",
            "LLM_RETRY_BACKOFF": "0",
        })

        patcher, mock_client = _patch_httpx(_make_error_response(429))

        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()

        assert result is None
        assert mock_client.post.call_count == 2

    @pytest.mark.asyncio
    async def test_returns_none_on_timeout(self, enabled_env):
        mod = _reload_module(enabled_env)
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("timed out"))

        with patch("app.services.ai_provider.httpx.AsyncClient") as MockCls:
            MockCls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            MockCls.return_value.__aexit__ = AsyncMock(return_value=False)
            result = await mod.call_llm("sys", "usr")

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_network_error(self, enabled_env):
        mod = _reload_module(enabled_env)
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(
            side_effect=httpx.ConnectError("connection refused")
        )

        with patch("app.services.ai_provider.httpx.AsyncClient") as MockCls:
            MockCls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            MockCls.return_value.__aexit__ = AsyncMock(return_value=False)
            result = await mod.call_llm("sys", "usr")

        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_malformed_json(self, enabled_env):
        """If LLM returns unexpected JSON structure, call_llm should return None."""
        mod = _reload_module(enabled_env)

        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json.return_value = {"unexpected_key": "no choices here"}  # malformed

        patcher, _ = _patch_httpx(resp)
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result is None

    @pytest.mark.asyncio
    async def test_returns_none_on_empty_choices(self, enabled_env):
        """Empty choices list should not crash — returns None."""
        mod = _reload_module(enabled_env)

        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json.return_value = {"choices": []}

        patcher, _ = _patch_httpx(resp)
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result is None


# ── Retry metric ──────────────────────────────────────────────────────────────
def _retry_count(provider: str, failure_type: str) -> float:
    from prometheus_client import REGISTRY

    return (
        REGISTRY.get_sample_value(
            "qyverixai_llm_provider_retries_total",
            {"provider": provider, "failure_type": failure_type},
        )
        or 0.0
    )


def _patch_client_sequence(outcomes: list):
    """Patch httpx.AsyncClient so successive post() calls yield `outcomes`.

    Each item is either a response object or an exception to raise.
    """
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(side_effect=outcomes)
    patcher = patch("app.services.ai_provider.httpx.AsyncClient")
    mock_cls = patcher.start()
    mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
    return patcher, mock_client


class TestCallLlmRetryMetric:

    @pytest.mark.asyncio
    async def test_failure_then_success_counts_one_retry(self, enabled_env):
        mod = _reload_module({**enabled_env, "LLM_RETRY_BACKOFF": "0"})
        before = _retry_count("openai", "http_error")
        patcher, client = _patch_client_sequence(
            [_make_error_response(503), _make_llm_response("ok")]
        )
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result == "ok"
        assert client.post.await_count == 2
        assert _retry_count("openai", "http_error") == before + 1

    @pytest.mark.asyncio
    async def test_success_on_first_attempt_counts_nothing(self, enabled_env):
        mod = _reload_module({**enabled_env, "LLM_RETRY_BACKOFF": "0"})
        before = _retry_count("openai", "http_error")
        patcher, _ = _patch_httpx(_make_llm_response("ok"))
        try:
            await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert _retry_count("openai", "http_error") == before

    @pytest.mark.asyncio
    async def test_labels_use_provider_and_failure_type(self, groq_env):
        mod = _reload_module({**groq_env, "LLM_RETRY_BACKOFF": "0"})
        before_timeout = _retry_count("groq", "timeout")
        before_conn = _retry_count("groq", "connection_error")
        patcher, _ = _patch_client_sequence(
            [
                httpx.TimeoutException("timed out"),
                httpx.ConnectError("refused"),
                _make_llm_response("ok"),
            ]
        )
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result == "ok"
        assert _retry_count("groq", "timeout") == before_timeout + 1
        assert _retry_count("groq", "connection_error") == before_conn + 1

    @pytest.mark.asyncio
    async def test_exhausted_retries_count_only_actual_retries(self, enabled_env):
        mod = _reload_module(
            {**enabled_env, "LLM_RETRY_BACKOFF": "0", "LLM_MAX_RETRIES": "2"}
        )
        before = _retry_count("openai", "http_error")
        patcher, client = _patch_client_sequence([_make_error_response(500)] * 3)
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result is None
        # 3 attempts = 2 retries; the final failure is not a retry.
        assert client.post.await_count == 3
        assert _retry_count("openai", "http_error") == before + 2

    @pytest.mark.asyncio
    async def test_non_retryable_client_error_counts_nothing(self, enabled_env):
        mod = _reload_module({**enabled_env, "LLM_RETRY_BACKOFF": "0"})
        before = _retry_count("openai", "http_error")
        patcher, client = _patch_client_sequence([_make_error_response(401)])
        try:
            result = await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert result is None
        assert client.post.await_count == 1
        assert _retry_count("openai", "http_error") == before

    @pytest.mark.asyncio
    async def test_metrics_disabled_skips_counter(self, enabled_env, monkeypatch):
        mod = _reload_module({**enabled_env, "LLM_RETRY_BACKOFF": "0"})
        monkeypatch.setenv("METRICS_ENABLED", "false")
        before = _retry_count("openai", "http_error")
        patcher, _ = _patch_client_sequence(
            [_make_error_response(500), _make_llm_response("ok")]
        )
        try:
            await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        assert _retry_count("openai", "http_error") == before

    @pytest.mark.asyncio
    async def test_retry_series_exposed_on_metrics_endpoint(self, enabled_env):
        from app.main import app
        from fastapi.testclient import TestClient

        mod = _reload_module({**enabled_env, "LLM_RETRY_BACKOFF": "0"})
        patcher, _ = _patch_client_sequence(
            [_make_error_response(502), _make_llm_response("ok")]
        )
        try:
            await mod.call_llm("sys", "usr")
        finally:
            patcher.stop()
        body = TestClient(app).get("/metrics").text
        assert (
            'qyverixai_llm_provider_retries_total{failure_type="http_error",'
            'provider="openai"}' in body
        )


class TestCallLlmRegression:

    @pytest.mark.asyncio
    async def test_zero_retries_makes_single_attempt(self, enabled_env):
        mod = _reload_module(
            {
                **enabled_env,
                "LLM_MAX_RETRIES": "0",
            }
        )

        patcher, client = _patch_httpx(_make_error_response(503))
        try:
            with patch.object(mod.asyncio, "sleep", new_callable=AsyncMock) as sleep:
                result = await mod.call_llm("sys", "usr")
                sleep.assert_not_awaited()
        finally:
            patcher.stop()

        assert result is None
        assert client.post.await_count == 1

    @pytest.mark.asyncio
    async def test_exponential_backoff(self, enabled_env):
        mod = _reload_module(
            {
                **enabled_env,
                "LLM_MAX_RETRIES": "3",
                "LLM_RETRY_BACKOFF": "0.5",
            }
        )

        patcher, client = _patch_client_sequence(
            [
                _make_error_response(429),
                _make_error_response(503),
                _make_error_response(500),
                _make_llm_response("  recovered  "),
            ]
        )

        try:
            with patch.object(mod.asyncio, "sleep", new_callable=AsyncMock) as sleep:
                result = await mod.call_llm("sys", "usr")
                assert [call.args for call in sleep.await_args_list] == [
                    (0.5,),
                    (1.0,),
                    (2.0,),
                ]
        finally:
            patcher.stop()

        assert result == "recovered"
        assert client.post.await_count == 4

    @pytest.mark.asyncio
    @pytest.mark.parametrize("status_code", [400, 403, 404, 422])
    async def test_client_errors_do_not_retry(self, enabled_env, status_code):
        mod = _reload_module(
            {
                **enabled_env,
                "LLM_MAX_RETRIES": "3",
            }
        )

        patcher, client = _patch_httpx(_make_error_response(status_code))
        try:
            with patch.object(mod.asyncio, "sleep", new_callable=AsyncMock) as sleep:
                result = await mod.call_llm("sys", "usr")
                sleep.assert_not_awaited()
        finally:
            patcher.stop()

        assert result is None
        assert client.post.await_count == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize("content", [None, 123, [], {}])
    async def test_invalid_content_does_not_retry(self, enabled_env, content):
        mod = _reload_module(
            {
                **enabled_env,
                "LLM_MAX_RETRIES": "3",
            }
        )

        patcher, client = _patch_httpx(_make_llm_response(content))
        try:
            with patch.object(mod.asyncio, "sleep", new_callable=AsyncMock) as sleep:
                result = await mod.call_llm("sys", "usr")
                sleep.assert_not_awaited()
        finally:
            patcher.stop()

        assert result is None
        assert client.post.await_count == 1

    @pytest.mark.asyncio
    async def test_disabled_provider_makes_no_http_request(self, enabled_env):
        mod = _reload_module(
            {
                **enabled_env,
                "LLM_ENABLED": "false",
            }
        )

        with patch.object(mod.httpx, "AsyncClient") as client:
            result = await mod.call_llm("sys", "usr")

        assert result is None
        client.assert_not_called()


class TestCallLlmErrorMappingAndSanitization:
    @pytest.mark.asyncio
    async def test_invalid_base_url_fails_fast_without_retries(self, enabled_env):
        mod = _reload_module(
            {
                **enabled_env,
                "LLM_BASE_URL": "not-a-valid-url",
                "LLM_MAX_RETRIES": "3",
            }
        )
        with patch.object(mod.httpx, "AsyncClient") as mock_cls:
            result = await mod.call_llm_detailed("sys", "usr")

        mock_cls.assert_not_called()
        assert result["success"] is False
        assert result["content"] is None
        assert result["failure_type"] == "configuration_error"
        assert result["retryable"] is False
        assert result["fallback_available"] is True

    @pytest.mark.asyncio
    async def test_json_decode_error_maps_to_invalid_response_without_retry(
        self, enabled_env
    ):
        mod = _reload_module({**enabled_env, "LLM_MAX_RETRIES": "3"})
        resp = MagicMock()
        resp.raise_for_status = MagicMock()
        resp.json.side_effect = ValueError("Expecting value: line 1 column 1")

        patcher, client = _patch_httpx(resp)
        try:
            with patch.object(mod.asyncio, "sleep", new_callable=AsyncMock) as sleep:
                result = await mod.call_llm_detailed("sys", "usr")
                sleep.assert_not_awaited()
        finally:
            patcher.stop()

        assert client.post.await_count == 1
        assert result["success"] is False
        assert result["failure_type"] == "invalid_response"
        assert result["fallback_available"] is True

    @pytest.mark.asyncio
    async def test_unexpected_exception_does_not_leak_internal_details_in_logs(
        self, enabled_env, caplog
    ):
        mod = _reload_module({**enabled_env, "LLM_MAX_RETRIES": "2"})
        secret_msg = "secret-internal-token-sk-99999"
        mock_client = AsyncMock()
        mock_client.post = AsyncMock(side_effect=RuntimeError(secret_msg))

        with (
            caplog.at_level("ERROR", logger="ai_provider"),
            patch("app.services.ai_provider.httpx.AsyncClient") as mock_cls,
        ):
            mock_cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            mock_cls.return_value.__aexit__ = AsyncMock(return_value=False)
            result = await mod.call_llm_detailed("sys", "usr")

        assert result["success"] is False
        assert result["failure_type"] == "unexpected_error"
        assert result["error"] is not None
        assert secret_msg not in result["error"]
        assert all(secret_msg not in rec.getMessage() for rec in caplog.records)

    @pytest.mark.asyncio
    async def test_timeout_and_provider_errors_produce_consistent_response_shapes(
        self, enabled_env
    ):
        mod = _reload_module(
            {**enabled_env, "LLM_MAX_RETRIES": "1", "LLM_RETRY_BACKOFF": "0"}
        )
        patcher, _ = _patch_client_sequence(
            [
                httpx.TimeoutException("read timeout"),
                httpx.TimeoutException("read timeout"),
            ]
        )
        try:
            timeout_res = await mod.call_llm_detailed("sys", "usr")
        finally:
            patcher.stop()

        assert set(timeout_res.keys()) == {
            "success",
            "content",
            "error",
            "provider",
            "failure_type",
            "retryable",
            "retry_suggestion",
            "fallback_available",
        }
        assert timeout_res["success"] is False
        assert timeout_res["failure_type"] == "timeout"
        assert timeout_res["retryable"] is True
        assert timeout_res["fallback_available"] is True


@pytest.mark.asyncio
async def test_provider_latency_counts_retry_attempts(enabled_env, monkeypatch):
    from prometheus_client import REGISTRY

    mod = _reload_module({**enabled_env, "LLM_RETRY_BACKOFF": "0"})
    monkeypatch.setenv("METRICS_ENABLED", "true")

    metric = "qyverixai_llm_provider_request_duration_seconds_count"
    labels = {"provider": "openai"}
    before = REGISTRY.get_sample_value(metric, labels) or 0.0

    patcher, client = _patch_client_sequence(
        [_make_error_response(503), _make_llm_response("ok")]
    )

    try:
        result = await mod.call_llm("sys", "usr")
    finally:
        patcher.stop()

    assert result == "ok"
    assert client.post.await_count == 2
    assert REGISTRY.get_sample_value(metric, labels) == before + 2


class TestCallLlmInputValidation:

    @pytest.mark.asyncio
    @pytest.mark.parametrize("invalid", [None, 123, True, [], {}, "", "   ", "\t\n"])
    @pytest.mark.parametrize("field", ["system", "user"])
    async def test_rejects_invalid_prompts(self, enabled_env, invalid, field):
        from fastapi import HTTPException

        mod = _reload_module(enabled_env)
        prompts = {"system": "system prompt", "user": "user prompt"}
        prompts[field] = invalid

        with patch.object(mod.httpx, "AsyncClient") as client:
            with pytest.raises(HTTPException) as exc:
                await mod.call_llm(**prompts)

            assert exc.value.status_code == 422
            assert exc.value.detail == f"{field} must be a non-empty string"
            client.assert_not_called()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("prompt", ["a", "  valid prompt  "])
    async def test_accepts_valid_prompts(self, enabled_env, prompt):
        mod = _reload_module(enabled_env)
        patcher, client = _patch_httpx(_make_llm_response("ok"))

        try:
            result = await mod.call_llm(prompt, prompt)
        finally:
            patcher.stop()

        assert result == "ok"
        payload = client.post.call_args.kwargs["json"]
        assert payload["messages"][0]["content"] == prompt
        assert payload["messages"][1]["content"] == prompt
