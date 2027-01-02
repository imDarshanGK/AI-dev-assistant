"""Unit tests for shared helpers extracted in backend/app/routers/user_data.py."""

from __future__ import annotations

import logging
import os
import sys

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as OrmSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.database import Base  # noqa: E402
from app.models import FavoriteResult, QueryHistory, User  # noqa: E402
from app.observability import USER_DATA_HISTORY_OPERATIONS_TOTAL  # noqa: E402
from app.routers import user_data as user_data_router  # noqa: E402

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


def _create_user(db: OrmSession, email: str = "ud_helper@example.com") -> User:
    user = User(email=email, password_hash="hashed")
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def test_create_owned_record_persists_serializes_and_records_metrics(caplog):
    db = TEST_SESSION_LOCAL()
    try:
        user = _create_user(db)
        before = USER_DATA_HISTORY_OPERATIONS_TOTAL.labels(
            operation="create", result="success"
        )._value.get()

        with caplog.at_level(logging.INFO, logger="app.routers.user_data"):
            with user_data_router._observe_user_data_op(
                resource="history",
                operation="create",
                user_id=user.id,
                counter=USER_DATA_HISTORY_OPERATIONS_TOTAL,
            ) as ctx:
                created = user_data_router._create_owned_record(
                    db,
                    QueryHistory,
                    user_id=user.id,
                    operation="create_history",
                    log_event="user_history_created",
                    id_field="history_id",
                    ctx=ctx,
                    action="analyze",
                    code="x = 1",
                    result_json='{"ok": true}',
                )

        schema = user_data_router._to_history_record(created)
        assert schema.id == created.id
        assert schema.action == "analyze"
        assert (
            USER_DATA_HISTORY_OPERATIONS_TOTAL.labels(
                operation="create", result="success"
            )._value.get()
            == before + 1
        )
        assert any("user_history_created" in r.message for r in caplog.records)
    finally:
        db.close()


def test_delete_owned_record_enforces_ownership_and_deletes():
    db = TEST_SESSION_LOCAL()
    try:
        owner = _create_user(db, "owner@example.com")
        other = _create_user(db, "other@example.com")

        ctx = user_data_router._OperationContext(start=0.0)
        fav = user_data_router._create_owned_record(
            db,
            FavoriteResult,
            user_id=owner.id,
            operation="create_favorite",
            log_event="user_favorite_created",
            id_field="favorite_id",
            ctx=ctx,
            title="My fav",
            action="analyze",
            code="x = 1",
            result_json="{}",
        )
        fav_schema = user_data_router._to_favorite_record(fav)
        assert fav_schema.title == "My fav"

        with pytest.raises(HTTPException) as exc_info:
            user_data_router._delete_owned_record(
                db,
                FavoriteResult,
                record_id=fav.id,
                user_id=other.id,
                operation="delete_favorite",
                not_found_detail="Favorite not found",
                log_event="user_favorite_deleted",
                id_field="favorite_id",
                ctx=ctx,
            )
        assert exc_info.value.status_code == 404

        user_data_router._delete_owned_record(
            db,
            FavoriteResult,
            record_id=fav.id,
            user_id=owner.id,
            operation="delete_favorite",
            not_found_detail="Favorite not found",
            log_event="user_favorite_deleted",
            id_field="favorite_id",
            ctx=ctx,
        )
        assert db.get(FavoriteResult, fav.id) is None
    finally:
        db.close()


def test_create_owned_record_rolls_back_and_raises_503_on_sql_error(monkeypatch):
    db = TEST_SESSION_LOCAL()
    try:
        user = _create_user(db, "ud_sqlerr@example.com")
        rolled_back = {"count": 0}
        original_rollback = db.rollback

        def _track_rollback():
            rolled_back["count"] += 1
            return original_rollback()

        def _fail_commit():
            raise OperationalError("COMMIT", {}, Exception("db down"))

        monkeypatch.setattr(db, "commit", _fail_commit)
        monkeypatch.setattr(db, "rollback", _track_rollback)

        with pytest.raises(HTTPException) as exc_info:
            user_data_router._create_owned_record(
                db,
                QueryHistory,
                user_id=user.id,
                operation="create_history",
                log_event="user_history_created",
                id_field="history_id",
                ctx=user_data_router._OperationContext(start=0.0),
                action="analyze",
                code="x = 1",
                result_json="{}",
            )
        assert exc_info.value.status_code == 503
        assert rolled_back["count"] == 1
    finally:
        db.close()
