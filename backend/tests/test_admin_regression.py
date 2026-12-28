"""Regression coverage for admin lookups, permissions and audit history."""

from collections.abc import Iterator
from unittest.mock import Mock

import pytest
from app.database import Base, get_db
from app.models import AuditLog, User
from app.routers.admin import _get_user_or_404, router
from app.security import create_access_token
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool


def test_lookup_returns_requested_user() -> None:
    """Look up the target user even when the acting admin has a different ID."""
    db = Mock(spec=Session)
    user = User(id=2)
    db.get.return_value = user

    assert _get_user_or_404(db, user_id=2, actor_id=1) is user
    db.get.assert_called_once_with(User, 2)


def test_lookup_missing_user_returns_404() -> None:
    """Return 404 when the target account does not exist."""
    db = Mock(spec=Session)
    db.get.return_value = None

    with pytest.raises(HTTPException) as error:
        _get_user_or_404(db, user_id=2, actor_id=1)

    assert error.value.status_code == 404


def test_lookup_database_failure_returns_503_without_leaking_details() -> None:
    """Report database failures without exposing the underlying error."""
    db = Mock(spec=Session)
    db.get.side_effect = SQLAlchemyError("internal database failure")

    with pytest.raises(HTTPException) as error:
        _get_user_or_404(db, user_id=2, actor_id=1)

    assert error.value.status_code == 503
    assert "internal database failure" not in error.value.detail


@pytest.fixture
def engine() -> Iterator[Engine]:
    """Seed an isolated in-memory database with two admins and a regular user."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            for user_id, role in [(1, True), (2, True), (3, False)]:
                db.add(
                    User(
                        id=user_id,
                        email=f"user{user_id}@example.com",
                        password_hash="unused",
                        is_admin=role,
                    )
                )
            db.commit()
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def client(engine: Engine) -> Iterator[TestClient]:
    """Exercise the admin router with real authentication and the test database."""
    app = FastAPI()
    app.include_router(router)

    def override_db() -> Iterator[Session]:
        """Open a fresh session for each request."""
        with Session(engine) as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    with TestClient(app) as client:
        yield client


def auth(user_id: int) -> dict[str, str]:
    """Build a bearer authorization header for a seeded user."""
    return {"Authorization": f"Bearer {create_access_token(user_id)}"}


@pytest.mark.parametrize("actor_id, status", [(None, 401), (3, 403)])
@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_unauthorized_writes_leave_user_and_audit_log_unchanged(
    client: TestClient, engine: Engine, actor_id: int | None, status: int, method: str
) -> None:
    """Reject anonymous and non-admin writes without changing either table."""
    headers = auth(actor_id) if actor_id else {}
    if method == "PUT":
        response = client.put(
            "/admin/users/2/role", headers=headers, json={"is_admin": False}
        )
    else:
        response = client.delete("/admin/users/2", headers=headers)

    assert response.status_code == status
    with Session(engine) as db:
        target = db.get(User, 2)
        assert target is not None and target.is_admin is True
        assert db.scalar(select(AuditLog)) is None


def test_demotion_is_logged_and_revokes_access_with_existing_token(
    client: TestClient,
) -> None:
    """Record the demotion and deny admin access with the original token."""
    target_headers = auth(2)
    assert client.get("/admin/audit-logs", headers=target_headers).status_code == 200

    response = client.put(
        "/admin/users/2/role", headers=auth(1), json={"is_admin": False}
    )
    assert response.status_code == 200
    assert client.get("/admin/audit-logs", headers=target_headers).status_code == 403

    response = client.get("/admin/audit-logs", headers=auth(1))
    assert response.status_code == 200
    (entry,) = response.json()
    assert entry["actor_id"] == 1
    assert entry["target_id"] == "2"
    assert entry["action"] == "user.role_update"
    assert entry["details"]["from"] is True
    assert entry["details"]["to"] is False


def test_audit_filters_apply_before_newest_first_pagination(
    client: TestClient, engine: Engine
) -> None:
    """Apply the offset and limit only to entries matching both filters."""
    with Session(engine) as db:
        for entry_id, actor_id, action in [
            (1, 1, "user.role_update"),
            (2, 1, "user.role_update"),
            (3, 1, "user.delete"),
            (4, 2, "user.role_update"),
            (5, 1, "user.role_update"),
            (6, 1, "user.role_update"),
        ]:
            db.add(
                AuditLog(
                    id=entry_id,
                    actor_id=actor_id,
                    actor_email=f"user{actor_id}@example.com",
                    action=action,
                )
            )
        db.commit()

    # Matching IDs are 6, 5, 2, 1. Skip the first and take the next two.
    response = client.get(
        "/admin/audit-logs",
        headers=auth(1),
        params={"actor_id": 1, "action": "user.role_update", "offset": 1, "limit": 2},
    )
    assert response.status_code == 200
    assert [entry["id"] for entry in response.json()] == [5, 2]
