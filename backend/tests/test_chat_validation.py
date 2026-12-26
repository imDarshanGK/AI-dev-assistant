"""Validation tests for the /chat and /chat/message endpoints."""

import pytest
from app import main as app_main
from app.routers import chat as chat_router
from fastapi.testclient import TestClient

client = TestClient(app_main.app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _reset_chat_env(monkeypatch):
    app_main._request_counts.clear()
    monkeypatch.setattr(chat_router.llm_analysis_client, "enabled", False)
    yield
    app_main._request_counts.clear()


def test_chat_accepts_valid_payload_at_boundaries():
    payload = {
        "message": "a" * 4_000,
        "code": "def f():\n    return 1\n",
        "history": ["turn"] * 20,
    }
    response = client.post("/chat", json=payload)
    assert response.status_code == 200
    assert isinstance(response.json()["response"], str)


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/message"])
def test_chat_rejects_missing_message(endpoint):
    response = client.post(endpoint, json={})
    assert response.status_code == 422


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/message"])
@pytest.mark.parametrize("bad_message", ["", "   ", "\t\n", "\x07\x00"])
def test_chat_rejects_blank_or_noise_only_message(endpoint, bad_message):
    response = client.post(endpoint, json={"message": bad_message})
    assert response.status_code == 422


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/message"])
def test_chat_rejects_oversized_message(endpoint):
    response = client.post(endpoint, json={"message": "a" * 4_001})
    assert response.status_code == 422


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/message"])
def test_chat_rejects_too_many_history_items(endpoint):
    response = client.post(endpoint, json={"message": "hi", "history": ["x"] * 21})
    assert response.status_code == 422


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/message"])
def test_chat_rejects_oversized_history_item(endpoint):
    response = client.post(endpoint, json={"message": "hi", "history": ["x" * 4_001]})
    assert response.status_code == 422


@pytest.mark.parametrize("level", ["beginner", "intermediate", "advanced"])
def test_chat_message_accepts_valid_levels(level):
    response = client.post("/chat/message", json={"message": "hi", "level": level})
    assert response.status_code == 200
    assert response.json()["mode"] == "ready+chat_fallback"


@pytest.mark.parametrize("raw_level", [" Beginner ", "INTERMEDIATE", "beginner\x07"])
def test_chat_message_normalizes_valid_level(raw_level):
    response = client.post("/chat/message", json={"message": "hi", "level": raw_level})
    assert response.status_code == 200


@pytest.mark.parametrize("bad_level", ["", "   ", "expert", "godmode", "x" * 100])
def test_chat_message_rejects_invalid_level(bad_level):
    response = client.post("/chat/message", json={"message": "hi", "level": bad_level})
    assert response.status_code == 422


@pytest.mark.parametrize("endpoint", ["/chat", "/chat/message"])
def test_chat_rejects_malformed_history_type(endpoint):
    response = client.post(endpoint, json={"message": "hi", "history": "not-a-list"})
    assert response.status_code == 422
