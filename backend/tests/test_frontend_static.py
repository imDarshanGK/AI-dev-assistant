"""Tests for static frontend assets served by the API."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_shared_brand_icon_is_served_for_the_frontend_favicon():
    response = client.get("/assets/icon.svg")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in response.text
