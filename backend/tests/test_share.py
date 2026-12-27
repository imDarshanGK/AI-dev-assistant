from datetime import UTC, datetime, timedelta

import pytest
from app.database import Base, get_db
from app.main import app
from app.models import AuditLog, SharedSnippet, User
from app.routers.share import _build_share_record, _is_share_expired, _parse_created_at
from app.security import get_current_user
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.sql import Select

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
    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as c:
        yield c
    if prev is None:
        app.dependency_overrides.pop(get_db, None)
    else:
        app.dependency_overrides[get_db] = prev


@pytest.fixture(autouse=True)
def _tables():
    Base.metadata.create_all(bind=TEST_ENGINE)
    yield
    Base.metadata.drop_all(bind=TEST_ENGINE)


def _signup_and_token(client) -> tuple[str, int]:
    resp = client.post(
        "/auth/signup",
        json={"email": "shareuser@example.com", "password": "StrongPass123!"},
    )
    assert resp.status_code == 200
    data = resp.json()
    return data["access_token"], data["user_id"]


def test_create_share_requires_auth(client):
    resp = client.post("/share/", json={"code": "x", "result": {"ok": True}})
    assert resp.status_code == 401


def test_create_and_fetch_share(client):
    token, user_id = _signup_and_token(client)

    payload = {
        "code": "print('hello')",
        "result": {"provider": "rule-based", "explanation": {"summary": "ok"}},
    }

    create_resp = client.post(
        "/share/", json=payload, headers={"Authorization": f"Bearer {token}"}
    )
    assert create_resp.status_code == 200

    share_id = create_resp.json()["id"]
    assert share_id
    assert create_resp.json()["user_id"] == user_id

    fetch_resp = client.get(f"/share/{share_id}")
    assert fetch_resp.status_code == 200

    data = fetch_resp.json()
    assert data["id"] == share_id
    assert data["code"] == payload["code"]
    assert data["result"] == payload["result"]
    assert data["user_id"] == user_id
    assert "created_at" in data


def test_share_accessible_after_owner_logout(client):
    token, _ = _signup_and_token(client)

    create_resp = client.post(
        "/share/",
        json={"code": "print('persist')", "result": {"msg": "should survive logout"}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert create_resp.status_code == 200
    share_id = create_resp.json()["id"]

    fetch_resp = client.get(f"/share/{share_id}")
    assert fetch_resp.status_code == 200
    assert fetch_resp.json()["code"] == "print('persist')"


def test_expired_share_returns_404(client):
    db = TEST_SESSION_LOCAL()

    record = SharedSnippet(
        token="expired123",
        code="print('old')",
        result_json='{"ok": true}',
        created_at=datetime.now(UTC) - timedelta(days=8),
    )
    db.add(record)
    db.commit()
    db.close()

    resp = client.get("/share/expired123")
    assert resp.status_code == 404
    assert "expired" in resp.json()["detail"].lower()


def test_v2_response_shape(client):
    """Regression test for Shared Router V2.

    Guards the V2 API contract introduced in PR #1062:
    - POST /share/ response uses 'id' (not the old V1 'token' field)
    - 'result' is a parsed dict, not a raw JSON string ('result_json')
    - 'user_id' is present in both the create and fetch responses
    - GET /share/{id} is fully public and requires no auth header
    """
    # Sign up and get a bearer token
    token, user_id = _signup_and_token(client)

    payload = {
        "code": "def add(a, b):\n    return a + b",
        "result": {"status": "clean", "score": 95},
    }

    # Step 1: Create a share (requires auth in V2)
    create_resp = client.post(
        "/share/",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert create_resp.status_code == 200

    body = create_resp.json()

    # V2 uses 'id', not 'token'
    assert "id" in body, "V2 response must have 'id' field, not 'token'"
    assert "token" not in body, "Old V1 'token' field must not appear in V2 response"

    # V2 returns 'result' as a parsed dict, not a raw JSON string
    assert "result" in body, "V2 response must have 'result' field"
    assert isinstance(body["result"], dict), "'result' must be a dict, not a string"
    assert (
        "result_json" not in body
    ), "Old V1 'result_json' field must not appear in V2 response"

    # V2 includes user_id in the create response
    assert (
        body["user_id"] == user_id
    ), "Create response must include the creator's user_id"

    share_id = body["id"]

    # Step 2: Fetch the share with NO auth header (anonymous access)
    # This is the core V2 regression: GET must be fully public
    fetch_resp = client.get(f"/share/{share_id}")  # no Authorization header
    assert (
        fetch_resp.status_code == 200
    ), "GET /share/{id} must be public — no auth required"

    fetched = fetch_resp.json()

    # Fetched response also follows V2 shape
    assert fetched["id"] == share_id
    assert isinstance(fetched["result"], dict), "Fetched 'result' must be a parsed dict"
    assert (
        fetched["user_id"] == user_id
    ), "Fetched response must include the creator's user_id"
    assert fetched["code"] == payload["code"]
    assert fetched["result"] == payload["result"]


def test_delete_share_authorization(client):
    db = TEST_SESSION_LOCAL()

    # 1. Create our pretend users in the database
    owner = User(email="owner@test.com", password_hash="fake_pass", is_admin=False)
    admin = User(email="admin@test.com", password_hash="fake_pass", is_admin=True)
    stranger = User(
        email="stranger@test.com", password_hash="fake_pass", is_admin=False
    )
    db.add_all([owner, admin, stranger])
    db.commit()

    # 2. Create pretend shares owned by the 'owner'
    share1 = SharedSnippet(
        token="token1", code="print('1')", result_json="{}", user_id=owner.id
    )
    share2 = SharedSnippet(
        token="token2", code="print('2')", result_json="{}", user_id=owner.id
    )
    db.add_all([share1, share2])
    db.commit()

    # 3. Test Scenario A: Stranger tries to delete (Should Fail - 403)
    app.dependency_overrides[get_current_user] = lambda: stranger
    resp_stranger = client.delete("/share/token1")
    assert resp_stranger.status_code == 403

    # 4. Test Scenario B: Owner tries to delete (Should Succeed - 204)
    app.dependency_overrides[get_current_user] = lambda: owner
    resp_owner = client.delete("/share/token1")
    assert resp_owner.status_code == 204

    # 5. Test Scenario C: Admin tries to delete (Should Succeed - 204)
    app.dependency_overrides[get_current_user] = lambda: admin
    resp_admin = client.delete("/share/token2")
    assert resp_admin.status_code == 204

    # Cleanup our overrides and close database
    app.dependency_overrides.clear()
    db.close()


def test_get_unknown_share_returns_404(client):
    resp = client.get("/share/does-not-exist-token")
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


def test_delete_share_requires_auth(client):
    resp = client.delete("/share/any-token")
    assert resp.status_code == 401


def test_delete_unknown_share_returns_404(client):
    token, _ = _signup_and_token(client)
    resp = client.delete(
        "/share/does-not-exist-token",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


def test_delete_share_removes_record_and_audits_without_token(client):
    token, user_id = _signup_and_token(client)
    create_resp = client.post(
        "/share/",
        json={"code": "print('bye')", "result": {"score": 80}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert create_resp.status_code == 200
    share_id = create_resp.json()["id"]

    delete_resp = client.delete(
        f"/share/{share_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert delete_resp.status_code == 204
    assert client.get(f"/share/{share_id}").status_code == 404

    db = TEST_SESSION_LOCAL()
    try:
        entries = (
            db.execute(select(AuditLog).where(AuditLog.action == "delete_share"))
            .scalars()
            .all()
        )
        assert len(entries) == 1
        assert entries[0].actor_id == user_id
        assert entries[0].target_type == "SharedSnippet"
        assert entries[0].details is not None
        assert share_id not in entries[0].details
    finally:
        db.close()


def test_create_share_retries_and_succeeds_after_token_collision(client, monkeypatch):
    token, _ = _signup_and_token(client)
    first = client.post(
        "/share/",
        json={"code": "x = 1", "result": {"ok": True}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert first.status_code == 200
    taken_id = first.json()["id"]

    candidates = iter([taken_id, "fresh-unique-id"])
    monkeypatch.setattr(
        "app.routers.share.secrets.token_urlsafe", lambda _n: next(candidates)
    )

    second = client.post(
        "/share/",
        json={"code": "x = 2", "result": {"ok": True}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert second.status_code == 200
    assert second.json()["id"] == "fresh-unique-id"


def test_create_share_returns_500_when_token_generation_collides(client, monkeypatch):
    token, _ = _signup_and_token(client)
    first = client.post(
        "/share/",
        json={"code": "x = 1", "result": {"ok": True}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert first.status_code == 200
    taken_id = first.json()["id"]

    monkeypatch.setattr("app.routers.share.secrets.token_urlsafe", lambda _n: taken_id)

    failed = client.post(
        "/share/",
        json={"code": "x = 2", "result": {"ok": True}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert failed.status_code == 500
    assert failed.json()["detail"] == "Could not create share token"


def test_create_share_rejects_empty_code(client):
    token, _ = _signup_and_token(client)
    resp = client.post(
        "/share/",
        json={"code": "", "result": {"ok": True}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 422


class _OrmMissSession:
    """Wrap a SQLAlchemy session so ORM Select misses trigger the raw-SQL fallback."""

    def __init__(self, inner):
        self._inner = inner

    def execute(self, statement, *args, **kwargs):
        if isinstance(statement, Select):
            return type(
                "_EmptyResult", (), {"scalar_one_or_none": staticmethod(lambda: None)}
            )()
        return self._inner.execute(statement, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def _insert_raw_share(token: str, created_at: str) -> None:
    db = TEST_SESSION_LOCAL()
    try:
        db.execute(
            text(
                "INSERT INTO shares (token, user_id, code, result_json, created_at) "
                "VALUES (:t, NULL, :c, :r, :ts)"
            ),
            {
                "t": token,
                "c": "print('fallback')",
                "r": '{"status": "ok"}',
                "ts": created_at,
            },
        )
        db.commit()
    finally:
        db.close()


def _override_db_with_orm_miss():
    db = TEST_SESSION_LOCAL()
    try:
        yield _OrmMissSession(db)
    finally:
        db.close()


def _get_via_raw_fallback(client, token: str):
    prev = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = _override_db_with_orm_miss
    try:
        return client.get(f"/share/{token}")
    finally:
        if prev is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = prev


def test_get_share_raw_sql_fallback_parses_legacy_timestamp(client):
    recent_str = (datetime.now(UTC) - timedelta(days=1)).strftime(
        "%Y-%m-%d %H:%M:%S.%f"
    )
    _insert_raw_share("raw-active", recent_str)

    resp = _get_via_raw_fallback(client, "raw-active")

    assert resp.status_code == 200
    body = resp.json()
    assert body["id"] == "raw-active"
    assert body["action"] == "share"
    assert body["code"] == "print('fallback')"
    assert body["result"] == {"status": "ok"}
    assert body["created_at"].endswith("+00:00")


def test_get_share_raw_sql_fallback_rejects_expired_row(client):
    expired_str = (datetime.now(UTC) - timedelta(days=8)).strftime(
        "%Y-%m-%d %H:%M:%S.%f"
    )
    _insert_raw_share("raw-expired", expired_str)

    resp = _get_via_raw_fallback(client, "raw-expired")

    assert resp.status_code == 404
    assert "expired" in resp.json()["detail"].lower()


def test_get_share_raw_sql_fallback_rejects_malformed_created_at(client):
    _insert_raw_share("raw-bad-ts", "not-a-timestamp")

    resp = _get_via_raw_fallback(client, "raw-bad-ts")

    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


def test_parse_created_at_normalizes_naive_datetime_to_utc():
    value = datetime(2026, 12, 20, 10, 30)
    parsed = _parse_created_at(value)

    assert parsed == value.replace(tzinfo=UTC)
    assert parsed.tzinfo == UTC


def test_parse_created_at_supports_legacy_timestamp():
    value = "2026-12-26 10:30:00.000000"
    parsed = _parse_created_at(value)

    assert parsed == datetime(2026, 12, 26, 10, 30, tzinfo=UTC)


def test_parse_created_at_rejects_malformed_timestamp():
    assert _parse_created_at("not-a-timestamp") is None


def test_is_share_expired_checks_seven_day_limit():
    expired = datetime.now(UTC) - timedelta(days=8)
    recent = datetime.now(UTC) - timedelta(days=1)

    assert _is_share_expired(expired) is True
    assert _is_share_expired(recent) is False


def test_build_share_record_preserves_response_shape():
    created_at = datetime(2026, 12, 26, 10, 30, tzinfo=UTC)

    response = _build_share_record(
        token="test-token",
        user_id=42,
        code="print('hello')",
        result_json='{"ok": true}',
        created_at=created_at,
    )

    assert response.id == "test-token"
    assert response.user_id == 42
    assert response.action == "share"
    assert response.code == "print('hello')"
    assert response.result == {"ok": True}
    assert response.created_at == created_at.isoformat()
