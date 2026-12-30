"""Unit tests for shared helpers extracted in backend/app/routers/subscribe.py."""

from __future__ import annotations

import os
import sys

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app.database import Base  # noqa: E402
from app.models import DigestSubscription  # noqa: E402
from app.observability import UNSUBSCRIBE_POST_ATTEMPTS_TOTAL  # noqa: E402
from app.routers import subscribe as subscribe_router  # noqa: E402

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TEST_SESSION_LOCAL = sessionmaker(bind=TEST_ENGINE)


@pytest.fixture(autouse=True)
def _tables():
    Base.metadata.create_all(TEST_ENGINE)
    yield
    Base.metadata.drop_all(TEST_ENGINE)


def test_require_non_empty_text_trims_and_lowercases():
    assert (
        subscribe_router._require_non_empty_text("  Token123  ", "token", 20)
        == "Token123"
    )
    assert (
        subscribe_router._require_non_empty_text(
            "  User@Example.COM ", "email", 50, lowercase=True
        )
        == "user@example.com"
    )


@pytest.mark.parametrize("bad_val", [None, 42, "", "   ", "abcdef"])
def test_require_non_empty_text_rejects_invalid_values(bad_val):
    with pytest.raises(HTTPException) as exc_info:
        subscribe_router._require_non_empty_text(bad_val, "field", 5)
    assert exc_info.value.status_code == 422


def test_find_subscription_respects_active_only_flag():
    db = TEST_SESSION_LOCAL()
    try:
        db.add(
            DigestSubscription(
                email="inactive@example.com",
                is_active=False,
                unsubscribe_token="tok-inactive",
            )
        )
        db.commit()

        assert (
            subscribe_router._find_subscription(db, "inactive@example.com") is not None
        )
        assert (
            subscribe_router._find_subscription(
                db, "inactive@example.com", active_only=True
            )
            is None
        )
    finally:
        db.close()


def test_run_and_process_unsubscribe_shared_flow():
    db = TEST_SESSION_LOCAL()
    try:
        db.add(
            DigestSubscription(
                email="helper@example.com",
                is_active=True,
                unsubscribe_token="secret-tok",
            )
        )
        db.commit()

        assert (
            subscribe_router._process_unsubscribe(
                db,
                "HELPER@example.com",
                "wrong",
                UNSUBSCRIBE_POST_ATTEMPTS_TOTAL,
            )
            == "invalid_token"
        )

        clean_email, error = subscribe_router._run_unsubscribe(
            db,
            "  HELPER@example.com  ",
            "  secret-tok  ",
            UNSUBSCRIBE_POST_ATTEMPTS_TOTAL,
        )
        assert clean_email == "helper@example.com"
        assert error is None

        row = subscribe_router._find_subscription(db, "helper@example.com")
        assert row is not None
        assert row.is_active is False
    finally:
        db.close()
