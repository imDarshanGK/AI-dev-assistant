import pytest
from app.config import settings
from app.services.llm_analysis import LLMAnalysisClient, LLMAnalysisError


@pytest.mark.parametrize("limit", [10000, 20000, 60000])
def test_configured_code_limit(monkeypatch, limit):
    monkeypatch.setattr(settings, "max_code_chars", limit)

    code = "x" * limit
    assert LLMAnalysisClient._validate_code(code) == code

    with pytest.raises(LLMAnalysisError) as exc_info:
        LLMAnalysisClient._validate_code(code + "x")

    assert exc_info.value.error_code == "invalid_input"
    assert exc_info.value.retryable is False


@pytest.mark.parametrize("configured", [None, 0, -1, "10000", True])
def test_invalid_code_limit_uses_default(monkeypatch, configured):
    monkeypatch.setattr(settings, "max_code_chars", configured)

    assert LLMAnalysisClient._max_code_limit() == 50000


@pytest.mark.parametrize("role", [[], {}, 123, None, True, "invalid"])
def test_invalid_message_roles(role):
    with pytest.raises(LLMAnalysisError) as exc_info:
        LLMAnalysisClient._validate_messages([{"role": role, "content": "hello"}])

    assert exc_info.value.error_code == "invalid_input"
    assert exc_info.value.retryable is False


@pytest.mark.parametrize("role", ["system", "user", "assistant"])
def test_valid_message_roles(role):
    LLMAnalysisClient._validate_messages([{"role": role, "content": "hello"}])
