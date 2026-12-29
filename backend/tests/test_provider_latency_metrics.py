"""Regression tests for LLM provider latency instrumentation."""

import pytest
from app.observability import observe_llm_provider_latency
from prometheus_client import REGISTRY


def _sample(provider: str, suffix: str = "count") -> float:
    return float(
        REGISTRY.get_sample_value(
            f"qyverixai_llm_provider_request_duration_seconds_{suffix}",
            {"provider": provider},
        )
        or 0.0
    )


@pytest.mark.parametrize(
    "provider", ["openai", "groq", "together", "ollama", "unknown"]
)
def test_provider_latency_recorded(provider: str, monkeypatch) -> None:
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = _sample(provider)

    with observe_llm_provider_latency(provider):
        pass

    assert _sample(provider) == before + 1


def test_failed_attempt_records_latency(monkeypatch) -> None:
    monkeypatch.setenv("METRICS_ENABLED", "true")
    before = _sample("openai")

    with pytest.raises(TimeoutError):
        with observe_llm_provider_latency("openai"):
            raise TimeoutError("Provider timed out")

    assert _sample("openai") == before + 1


def test_disabled_metrics_skip_latency(monkeypatch) -> None:
    monkeypatch.setenv("METRICS_ENABLED", "false")
    before = _sample("openai")

    with observe_llm_provider_latency("openai"):
        pass

    assert _sample("openai") == before


def test_provider_labels_are_independent(monkeypatch) -> None:
    monkeypatch.setenv("METRICS_ENABLED", "true")
    openai_before = _sample("openai")
    groq_before = _sample("groq")

    with observe_llm_provider_latency("groq"):
        pass

    assert _sample("groq") == groq_before + 1
    assert _sample("openai") == openai_before
