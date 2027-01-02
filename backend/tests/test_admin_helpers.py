"""Unit tests for shared helpers extracted in backend/app/routers/admin.py."""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.database import Base  # noqa: E402
from app.models import AuditLog, User  # noqa: E402
from app.routers import admin as admin_router  # noqa: E402

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TEST_SESSION_LOCAL = sessionmaker(bind=TEST_ENGINE)


@pytest.fixture(autouse=True)
def _tables():
    Base.metadata.drop_all(TEST_ENGINE)
    Base.metadata.create_all(TEST_ENGINE)
    yield
    Base.metadata.drop_all(TEST_ENGINE)


def _create_user(db, email: str, is_admin: bool = False) -> User:
    user = User(email=email, password_hash="hashed", is_admin=is_admin)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_commit_audited_change_runs_mutation_commits_and_audits():
    db = TEST_SESSION_LOCAL()
    try:
        actor = _create_user(db, "admin_helper@example.com", is_admin=True)
        target = _create_user(db, "target_helper@example.com", is_admin=False)
        fake_request = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))

        def _promote() -> None:
            target.is_admin = True

        admin_router._commit_audited_change(
            db,
            operation="update_user_role",
            admin=actor,
            request=fake_request,
            action="user.role_update",
            target_id=target.id,
            details={"from": False, "to": True, "email": target.email},
            mutate=_promote,
        )

        refreshed = db.get(User, target.id)
        assert refreshed is not None
        assert refreshed.is_admin is True
        entries = db.execute(select(AuditLog)).scalars().all()
        assert len(entries) == 1
        assert entries[0].action == "user.role_update"
        assert entries[0].ip_address == "127.0.0.1"
    finally:
        db.close()


def test_commit_audited_change_rolls_back_and_raises_503_on_sql_error(monkeypatch):
    db = TEST_SESSION_LOCAL()
    try:
        actor = _create_user(db, "admin_err_helper@example.com", is_admin=True)
        target = _create_user(db, "target_err_helper@example.com", is_admin=False)
        fake_request = SimpleNamespace(client=None)

        rolled_back = {"count": 0}
        original_rollback = db.rollback

        def _track_rollback():
            rolled_back["count"] += 1
            return original_rollback()

        def _fail_commit():
            raise OperationalError("COMMIT", {}, Exception("admin commit outage"))

        monkeypatch.setattr(db, "commit", _fail_commit)
        monkeypatch.setattr(db, "rollback", _track_rollback)

        def _promote() -> None:
            target.is_admin = True

        with pytest.raises(HTTPException) as exc_info:
            admin_router._commit_audited_change(
                db,
                operation="update_user_role",
                admin=actor,
                request=fake_request,
                action="user.role_update",
                target_id=target.id,
                details={"from": False, "to": True},
                mutate=_promote,
            )

        assert exc_info.value.status_code == 503
        assert rolled_back["count"] == 1
        assert db.execute(select(AuditLog)).scalars().all() == []
    finally:
        db.close()
