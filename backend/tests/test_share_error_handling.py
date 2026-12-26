"""Error-handling tests for the share router (POST/GET/DELETE /share)."""

from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.sql import Select

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import SharedSnippet  # noqa: E402

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TEST_SESSION_LOCAL = sessionmaker(bind=TEST_ENGINE)

_ORIGINAL_COMMIT = OrmSession.commit
_ORIGINAL_ROLLBACK = OrmSession.rollback


def _override_db():
    db = TEST_SESSION_LOCAL()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client():
    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as test_client:
        yield test_client
    if prev is None:
        app.dependency_overrides.pop(get_db, None)
    else:
        app.dependency_overrides[get_db] = prev


@pytest.fixture(autouse=True)
def _tables():
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


def _signup_and_headers(client: TestClient) -> dict[str, str]:
    resp = client.post(
        "/auth/signup",
        json={"email": "shareerr@example.com", "password": "StrongPass123!"},
    )
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _simulate_commit_failure(
    monkeypatch: pytest.MonkeyPatch, fail_after: int = 0
) -> dict[str, int]:
    calls = {"rollback": 0, "attempts": 0}

    def flaky_commit(self, *args, **kwargs):
        calls["attempts"] += 1
        if calls["attempts"] > fail_after:
            raise OperationalError("COMMIT", {}, Exception("simulated DB failure"))
        return _ORIGINAL_COMMIT(self, *args, **kwargs)

    def tracking_rollback(self, *args, **kwargs):
        calls["rollback"] += 1
        return _ORIGINAL_ROLLBACK(self, *args, **kwargs)

    monkeypatch.setattr(OrmSession, "commit", flaky_commit)
    monkeypatch.setattr(OrmSession, "rollback", tracking_rollback)
    return calls


def test_create_share_db_failure_returns_503_and_rolls_back(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    headers = _signup_and_headers(client)

    with monkeypatch.context() as m:
        calls = _simulate_commit_failure(m)
        resp = client.post(
            "/share/",
            json={"code": "print(1)", "result": {"ok": True}},
            headers=headers,
        )

    assert resp.status_code == 503
    assert "database error" in resp.json()["detail"].lower()
    assert calls["rollback"] == 1

    db = TEST_SESSION_LOCAL()
    try:
        assert db.execute(select(SharedSnippet)).scalars().all() == []
    finally:
        db.close()


def test_get_share_db_failure_returns_503_without_leaking_internals(
    monkeypatch: pytest.MonkeyPatch,
):
    class BrokenSession:
        def get_bind(self):
            return TEST_ENGINE

        def execute(self, *args, **kwargs):
            raise OperationalError("SELECT", {}, Exception("secret-host-5432"))

    def broken_db():
        yield BrokenSession()

    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = broken_db
    try:
        with TestClient(app) as local_client:
            resp = local_client.get("/share/any-token")
    finally:
        if prev is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = prev

    assert resp.status_code == 503
    assert "database error" in resp.json()["detail"].lower()
    assert "secret-host-5432" not in resp.text


def test_get_share_raw_fallback_db_failure_returns_503():
    class FallbackFailSession:
        def get_bind(self):
            return TEST_ENGINE

        def execute(self, statement, *args, **kwargs):
            if isinstance(statement, Select):
                return type(
                    "_Empty", (), {"scalar_one_or_none": staticmethod(lambda: None)}
                )()
            raise OperationalError("SELECT", {}, Exception("secret-raw-failure"))

    def broken_fallback_db():
        yield FallbackFailSession()

    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = broken_fallback_db
    try:
        with TestClient(app) as local_client:
            resp = local_client.get("/share/fallback-token")
    finally:
        if prev is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = prev

    assert resp.status_code == 503
    assert "database error" in resp.json()["detail"].lower()
    assert "secret-raw-failure" not in resp.text


@pytest.mark.parametrize("bad_json", ["{not valid json", "[1, 2, 3]"])
def test_get_share_corrupted_payload_returns_clean_500(
    client: TestClient, bad_json: str
):
    db = TEST_SESSION_LOCAL()
    try:
        db.add(
            SharedSnippet(
                token="corrupt-share-token",
                code="x = 1",
                result_json=bad_json,
            )
        )
        db.commit()
    finally:
        db.close()

    resp = client.get("/share/corrupt-share-token")
    assert resp.status_code == 500
    assert resp.json()["detail"] == "Stored share payload is corrupted"


def test_get_share_raw_fallback_corrupted_payload_returns_clean_500():
    db = TEST_SESSION_LOCAL()
    try:
        db.execute(
            text(
                "INSERT INTO shares (token, user_id, code, result_json, created_at) "
                "VALUES (:t, NULL, :c, :r, :ts)"
            ),
            {
                "t": "raw-corrupt-token",
                "c": "x = 1",
                "r": "{bad",
                "ts": "2099-01-01T00:00:00+00:00",
            },
        )
        db.commit()
    finally:
        db.close()

    class OrmMissSession:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, statement, *args, **kwargs):
            if isinstance(statement, Select):
                return type(
                    "_Empty", (), {"scalar_one_or_none": staticmethod(lambda: None)}
                )()
            return self._inner.execute(statement, *args, **kwargs)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    def _override_miss():
        s = TEST_SESSION_LOCAL()
        try:
            yield OrmMissSession(s)
        finally:
            s.close()

    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override_miss
    try:
        with TestClient(app) as local_client:
            resp = local_client.get("/share/raw-corrupt-token")
    finally:
        if prev is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = prev

    assert resp.status_code == 500
    assert resp.json()["detail"] == "Stored share payload is corrupted"


def test_delete_share_db_failure_returns_503_and_rolls_back(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    headers = _signup_and_headers(client)
    create_resp = client.post(
        "/share/",
        json={"code": "print(1)", "result": {"ok": True}},
        headers=headers,
    )
    assert create_resp.status_code == 200
    share_id = create_resp.json()["id"]

    with monkeypatch.context() as m:
        calls = _simulate_commit_failure(m)
        del_resp = client.delete(f"/share/{share_id}", headers=headers)

    assert del_resp.status_code == 503
    assert calls["rollback"] == 1
    assert client.get(f"/share/{share_id}").status_code == 200
