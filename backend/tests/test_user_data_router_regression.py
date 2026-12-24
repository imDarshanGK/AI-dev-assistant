"""Regression tests for the user data router."""

from __future__ import annotations

import pytest
from app.database import Base, get_db
from app.main import app as fastapi_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TEST_SESSION_LOCAL = sessionmaker(bind=TEST_ENGINE)


def _override_db():
    db = TEST_SESSION_LOCAL()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client():
    previous_override = fastapi_app.dependency_overrides.get(get_db)
    fastapi_app.dependency_overrides[get_db] = _override_db

    with TestClient(fastapi_app) as test_client:
        yield test_client

    if previous_override is None:
        fastapi_app.dependency_overrides.pop(get_db, None)
    else:
        fastapi_app.dependency_overrides[get_db] = previous_override


@pytest.fixture(autouse=True)
def _recreate_tables():
    Base.metadata.drop_all(bind=TEST_ENGINE)
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


def _signup(
    client: TestClient, email: str, password: str = "StrongPass123!"
) -> dict[str, str]:
    response = client.post("/auth/signup", json={"email": email, "password": password})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _history_payload(code: str = "print(1)") -> dict[str, str]:
    return {"action": "analyze", "code": code, "result_json": '{"status": "ok"}'}


def _favorite_payload(title: str = "snippet") -> dict[str, str]:
    return {
        "title": title,
        "action": "analyze",
        "code": "print(1)",
        "result_json": '{"status": "ok"}',
    }


def test_user_data_routes_require_authentication(client: TestClient):
    assert client.get("/user/history").status_code == 401
    assert client.post("/user/history", json=_history_payload()).status_code == 401
    assert client.delete("/user/history").status_code == 401
    assert client.get("/user/favorites").status_code == 401
    assert client.post("/user/favorites", json=_favorite_payload()).status_code == 401
    assert client.delete("/user/favorites").status_code == 401


def test_history_list_honors_limit_and_offset(client: TestClient):
    headers = _signup(client, "history-page@example.com")
    ids = []
    for index in range(3):
        created = client.post(
            "/user/history", json=_history_payload(f"print({index})"), headers=headers
        )
        assert created.status_code == 200
        ids.append(created.json()["id"])

    newest_first = list(reversed(ids))
    page = client.get("/user/history?limit=1&offset=1", headers=headers)
    assert page.status_code == 200
    assert [row["id"] for row in page.json()] == [newest_first[1]]


def test_users_cannot_read_or_delete_each_others_history(client: TestClient):
    owner = _signup(client, "history-owner@example.com")
    other = _signup(client, "history-other@example.com")
    created = client.post("/user/history", json=_history_payload(), headers=owner)
    assert created.status_code == 200
    history_id = created.json()["id"]

    listed = client.get("/user/history", headers=other)
    assert listed.status_code == 200
    assert listed.json() == []

    deleted = client.delete(f"/user/history/{history_id}", headers=other)
    assert deleted.status_code == 404

    still_there = client.get("/user/history", headers=owner)
    assert [row["id"] for row in still_there.json()] == [history_id]


def test_delete_history_removes_only_that_record(client: TestClient):
    headers = _signup(client, "history-delete@example.com")
    first = client.post(
        "/user/history", json=_history_payload("print(1)"), headers=headers
    )
    second = client.post(
        "/user/history", json=_history_payload("print(2)"), headers=headers
    )
    assert first.status_code == 200
    assert second.status_code == 200

    deleted = client.delete(f"/user/history/{first.json()['id']}", headers=headers)
    assert deleted.status_code == 200
    remaining = client.get("/user/history", headers=headers)
    assert [row["id"] for row in remaining.json()] == [second.json()["id"]]


def test_users_cannot_read_or_delete_each_others_favorites(client: TestClient):
    owner = _signup(client, "fav-owner@example.com")
    other = _signup(client, "fav-other@example.com")
    created = client.post("/user/favorites", json=_favorite_payload(), headers=owner)
    assert created.status_code == 200
    favorite_id = created.json()["id"]

    listed = client.get("/user/favorites", headers=other)
    assert listed.status_code == 200
    assert listed.json() == []

    deleted = client.delete(f"/user/favorites/{favorite_id}", headers=other)
    assert deleted.status_code == 404

    still_there = client.get("/user/favorites", headers=owner)
    assert [row["id"] for row in still_there.json()] == [favorite_id]


def test_clear_favorites_only_affects_the_current_user(client: TestClient):
    owner = _signup(client, "fav-clear-owner@example.com")
    other = _signup(client, "fav-clear-other@example.com")
    assert (
        client.post("/user/favorites", json=_favorite_payload("owner"), headers=owner)
    ).status_code == 200
    other_created = client.post(
        "/user/favorites", json=_favorite_payload("other"), headers=other
    )
    assert other_created.status_code == 200

    cleared = client.delete("/user/favorites", headers=owner)
    assert cleared.status_code == 200
    assert cleared.json()["deleted"] == 1
    assert client.get("/user/favorites", headers=owner).json() == []
    remaining = client.get("/user/favorites", headers=other)
    assert [row["id"] for row in remaining.json()] == [other_created.json()["id"]]
