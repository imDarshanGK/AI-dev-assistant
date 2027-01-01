import json

import pytest
from fastapi.testclient import TestClient

from app.main import _request_counts, app

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate_rate_limit(monkeypatch):
    monkeypatch.setattr("app.main._request_counts", _request_counts.copy())
    yield


@pytest.mark.parametrize("endpoint", ["/analyze/", "/analyze/stream"])
@pytest.mark.parametrize("field", ["code", "language"])
def test_invalid_unicode_returns_422(endpoint, field):
    payload = {"code": "print(1)", "language": "python"}
    payload[field] = "\ud800"

    response = client.post(
        endpoint,
        content=json.dumps(payload, ensure_ascii=True),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (f"{field} must contain valid Unicode")


@pytest.mark.parametrize("endpoint", ["/analyze/", "/analyze/stream"])
def test_valid_unicode_is_accepted(endpoint):
    response = client.post(
        endpoint,
        json={"code": "print('नमस्ते')", "language": "python"},
    )
    assert response.status_code == 200


def test_get_stream_accepts_valid_unicode():
    response = client.get(
        "/analyze/stream",
        params={"code": "print('नमस्ते')", "language": "python"},
    )
    assert response.status_code == 200
