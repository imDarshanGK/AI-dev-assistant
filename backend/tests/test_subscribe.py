"""Regression tests for the subscribe router edge cases."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from app.database import Base, get_db
from app.main import app as fastapi_app
from app.models import DigestSubscription
from app.observability import SUBSCRIBE_ATTEMPTS_TOTAL
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# ── In-memory test database setup ─────────────────────────────────────────────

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


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(TEST_ENGINE)
    fastapi_app.dependency_overrides[get_db] = _override_db
    yield
    fastapi_app.dependency_overrides.clear()
    Base.metadata.drop_all(TEST_ENGINE)


client = TestClient(fastapi_app)


# ── Helper ────────────────────────────────────────────────────────────────────


def _get_token(email: str) -> str:
    """Subscribe and return the unsubscribe token from the test DB."""
    client.post("/subscribe/", json={"email": email})
    db = TEST_SESSION_LOCAL()
    try:
        sub = (
            db.query(DigestSubscription)
            .filter(DigestSubscription.email == email.lower())
            .first()
        )
        return sub.unsubscribe_token
    finally:
        db.close()


# ── Subscribe POST edge cases ─────────────────────────────────────────────────


def test_subscribe_new_email_returns_200():
    response = client.post("/subscribe/", json={"email": "newuser@example.com"})
    assert response.status_code == 200
    assert response.json()["email"] == "newuser@example.com"


def test_subscribe_duplicate_active_email_returns_409():
    email = "duplicate@example.com"
    client.post("/subscribe/", json={"email": email})

    response = client.post("/subscribe/", json={"email": email})

    assert response.status_code == 409
    assert "already subscribed" in response.json()["detail"].lower()


def test_concurrent_subscription_returns_duplicate() -> None:
    """Commit a competing request between the email lookup and insert."""
    email = "concurrent@example.com"

    def insert_first() -> str:
        with TEST_SESSION_LOCAL.begin() as other:
            other.add(DigestSubscription(email=email, unsubscribe_token="winner"))
        return "loser"

    duplicates = SUBSCRIBE_ATTEMPTS_TOTAL.labels(result="duplicate")
    before = duplicates._value.get()
    with patch("app.routers.subscribe._generate_token", side_effect=insert_first):
        response = client.post("/subscribe/", json={"email": email.upper()})

    assert response.status_code == 409
    assert response.json() == {
        "detail": "This email is already subscribed to the weekly digest."
    }
    assert duplicates._value.get() == before + 1
    with TEST_SESSION_LOCAL() as db:
        assert db.query(DigestSubscription).one().unsubscribe_token == "winner"


def test_token_collision_is_not_a_duplicate_email() -> None:
    """An unrelated uniqueness failure must not report a duplicate subscriber."""
    token = _get_token("original@example.com")
    with patch("app.routers.subscribe._generate_token", return_value=token):
        response = client.post("/subscribe/", json={"email": "other@example.com"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Could not save subscription."}


def test_failed_reactivation_preserves_inactive_subscription() -> None:
    """A failed commit should leave the original token and state intact."""
    email = "inactive@example.com"
    token = _get_token(email)
    client.post("/subscribe/unsubscribe", json={"email": email, "token": token})
    error = OperationalError("private statement", {}, RuntimeError("unavailable"))
    with patch("sqlalchemy.orm.Session.commit", side_effect=error):
        response = client.post("/subscribe/", json={"email": email})

    assert response.status_code == 500
    assert response.json() == {"detail": "Could not save subscription."}
    with TEST_SESSION_LOCAL() as db:
        sub = db.query(DigestSubscription).one()
        assert not sub.is_active
        assert sub.unsubscribe_token == token


def test_subscribe_email_is_normalized_to_lowercase():
    response = client.post("/subscribe/", json={"email": "UpperCase@Example.COM"})
    assert response.status_code == 200
    assert response.json()["email"] == "uppercase@example.com"


def test_subscribe_previously_unsubscribed_email_reactivates():
    email = "reactivate@example.com"
    token = _get_token(email)

    client.post("/subscribe/unsubscribe", json={"email": email, "token": token})

    response = client.post("/subscribe/", json={"email": email})

    assert response.status_code == 200
    assert "re-activated" in response.json()["message"].lower()


def test_subscribe_missing_email_field_returns_422():
    response = client.post("/subscribe/", json={})
    assert response.status_code == 422


def test_subscribe_empty_string_email_returns_422():
    response = client.post("/subscribe/", json={"email": ""})
    assert response.status_code == 422


def test_subscribe_invalid_email_format_returns_422():
    response = client.post("/subscribe/", json={"email": "not-an-email"})
    assert response.status_code == 422


# ── Unsubscribe POST edge cases ───────────────────────────────────────────────


def test_unsubscribe_post_valid_token_returns_200():
    email = "unsub_valid@example.com"
    token = _get_token(email)

    response = client.post(
        "/subscribe/unsubscribe", json={"email": email, "token": token}
    )

    assert response.status_code == 200
    assert "unsubscribed" in response.json()["message"].lower()


def test_unsubscribe_post_wrong_token_returns_403():
    email = "wrong_token@example.com"
    client.post("/subscribe/", json={"email": email})

    response = client.post(
        "/subscribe/unsubscribe",
        json={"email": email, "token": "completely_wrong_token"},
    )

    assert response.status_code == 403
    assert "invalid" in response.json()["detail"].lower()


def test_unsubscribe_post_unknown_email_returns_404():
    response = client.post(
        "/subscribe/unsubscribe",
        json={"email": "ghost@example.com", "token": "anytoken"},
    )
    assert response.status_code == 404


def test_unsubscribe_post_already_inactive_returns_404():
    email = "already_inactive@example.com"
    token = _get_token(email)

    client.post("/subscribe/unsubscribe", json={"email": email, "token": token})

    response = client.post(
        "/subscribe/unsubscribe", json={"email": email, "token": token}
    )

    assert response.status_code == 404


# ── Unsubscribe GET edge cases ────────────────────────────────────────────────


def test_unsubscribe_get_valid_params_returns_200():
    email = "get_unsub@example.com"
    token = _get_token(email)

    response = client.get(f"/subscribe/unsubscribe?email={email}&token={token}")

    assert response.status_code == 200
    assert "unsubscribed" in response.json()["message"].lower()


def test_unsubscribe_get_wrong_token_returns_friendly_message():
    email = "get_wrong_token@example.com"
    client.post("/subscribe/", json={"email": email})

    response = client.get(f"/subscribe/unsubscribe?email={email}&token=wrongtoken")

    assert response.status_code == 200
    assert "invalid" in response.json()["message"].lower()


def test_unsubscribe_get_unknown_email_returns_friendly_message():
    response = client.get(
        "/subscribe/unsubscribe?email=ghost2@example.com&token=anytoken"
    )

    assert response.status_code == 200
    assert "not found" in response.json()["message"].lower()


def test_unsubscribe_get_already_inactive_returns_friendly_message():
    email = "get_already_inactive@example.com"
    token = _get_token(email)

    client.get(f"/subscribe/unsubscribe?email={email}&token={token}")

    response = client.get(f"/subscribe/unsubscribe?email={email}&token={token}")

    assert response.status_code == 200
    assert "not found" in response.json()["message"].lower()
