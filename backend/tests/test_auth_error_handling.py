"""Error-handling tests for the auth router (/auth/signup, /login, /logout)."""

from __future__ import annotations

import os
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

CURRENT_DIR = os.path.dirname(__file__)
PROJECT_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, ".."))

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app.database import Base, get_db  # noqa: E402
from app.main import app as fastapi_app  # noqa: E402
from app.models import User  # noqa: E402
from app.security import get_current_user  # noqa: E402
from app.token_denylist import token_denylist  # noqa: E402

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TEST_SESSION_LOCAL = sessionmaker(bind=TEST_ENGINE)

_ORIGINAL_ROLLBACK = OrmSession.rollback


def _override_db():
    db = TEST_SESSION_LOCAL()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client():
    prev = fastapi_app.dependency_overrides.get(get_db)
    fastapi_app.dependency_overrides[get_db] = _override_db
    with TestClient(fastapi_app) as test_client:
        yield test_client
    if prev is None:
        fastapi_app.dependency_overrides.pop(get_db, None)
    else:
        fastapi_app.dependency_overrides[get_db] = prev


@pytest.fixture(autouse=True)
def _tables():
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


@pytest.fixture(autouse=True)
def _clear_denylist():
    token_denylist.clear()
    yield
    token_denylist.clear()


def test_signup_concurrent_integrity_error_returns_409_and_rolls_back(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    calls = {"rollback": 0}

    def raise_integrity(*args, **kwargs):
        raise IntegrityError("INSERT", {}, Exception("UNIQUE constraint failed"))

    def track_rollback(self, *args, **kwargs):
        calls["rollback"] += 1
        return _ORIGINAL_ROLLBACK(self, *args, **kwargs)

    monkeypatch.setattr(OrmSession, "commit", raise_integrity)
    monkeypatch.setattr(OrmSession, "rollback", track_rollback)

    resp = client.post(
        "/auth/signup",
        json={"email": "race@example.com", "password": "StrongPass123!"},
    )

    assert resp.status_code == 409
    assert resp.json()["detail"] == "Email already exists"
    assert calls["rollback"] == 1


def test_signup_db_failure_returns_503_and_rolls_back(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
):
    calls = {"rollback": 0}

    def raise_operational(*args, **kwargs):
        raise OperationalError("COMMIT", {}, Exception("internal-pg-host-99"))

    def track_rollback(self, *args, **kwargs):
        calls["rollback"] += 1
        return _ORIGINAL_ROLLBACK(self, *args, **kwargs)

    monkeypatch.setattr(OrmSession, "commit", raise_operational)
    monkeypatch.setattr(OrmSession, "rollback", track_rollback)

    resp = client.post(
        "/auth/signup",
        json={"email": "dbdown@example.com", "password": "StrongPass123!"},
    )

    assert resp.status_code == 503
    assert "database error" in resp.json()["detail"].lower()
    assert "internal-pg-host-99" not in resp.text
    assert calls["rollback"] == 1

    db = TEST_SESSION_LOCAL()
    try:
        assert db.execute(select(User)).scalars().all() == []
    finally:
        db.close()


def test_signup_lookup_db_failure_returns_503_without_leaking_internals():
    class BrokenSession:
        def execute(self, *args, **kwargs):
            raise OperationalError("SELECT", {}, Exception("secret-auth-db-host"))

    def broken_db():
        yield BrokenSession()

    prev = fastapi_app.dependency_overrides.get(get_db)
    fastapi_app.dependency_overrides[get_db] = broken_db
    try:
        with TestClient(fastapi_app) as local_client:
            resp = local_client.post(
                "/auth/signup",
                json={"email": "fail@example.com", "password": "StrongPass123!"},
            )
    finally:
        if prev is None:
            fastapi_app.dependency_overrides.pop(get_db, None)
        else:
            fastapi_app.dependency_overrides[get_db] = prev

    assert resp.status_code == 503
    assert "database error" in resp.json()["detail"].lower()
    assert "secret-auth-db-host" not in resp.text


def test_login_db_failure_returns_503_without_leaking_internals():
    class BrokenSession:
        def execute(self, *args, **kwargs):
            raise OperationalError("SELECT", {}, Exception("secret-login-db-host"))

    def broken_db():
        yield BrokenSession()

    prev = fastapi_app.dependency_overrides.get(get_db)
    fastapi_app.dependency_overrides[get_db] = broken_db
    try:
        with TestClient(fastapi_app) as local_client:
            resp = local_client.post(
                "/auth/login",
                json={"email": "fail@example.com", "password": "StrongPass123!"},
            )
    finally:
        if prev is None:
            fastapi_app.dependency_overrides.pop(get_db, None)
        else:
            fastapi_app.dependency_overrides[get_db] = prev

    assert resp.status_code == 503
    assert "database error" in resp.json()["detail"].lower()
    assert "secret-login-db-host" not in resp.text


def test_login_user_with_empty_password_hash_returns_401(client: TestClient):
    db = TEST_SESSION_LOCAL()
    try:
        db.add(User(email="blankhash@example.com", password_hash=""))
        db.commit()
    finally:
        db.close()

    resp = client.post(
        "/auth/login",
        json={"email": "blankhash@example.com", "password": "StrongPass123!"},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "Invalid credentials"


def test_logout_malformed_token_under_dependency_override_returns_401(
    client: TestClient,
):
    dummy_user = User(id=1, email="override@example.com", password_hash="ignored")
    prev_user = fastapi_app.dependency_overrides.get(get_current_user)
    fastapi_app.dependency_overrides[get_current_user] = lambda: dummy_user
    try:
        resp = client.post(
            "/auth/logout",
            headers={"Authorization": "Bearer not-a-jwt"},
        )
    finally:
        if prev_user is None:
            fastapi_app.dependency_overrides.pop(get_current_user, None)
        else:
            fastapi_app.dependency_overrides[get_current_user] = prev_user

    assert resp.status_code == 401
    assert resp.json()["detail"] == "Invalid token"
