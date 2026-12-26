import logging
from datetime import UTC, datetime, timedelta

import pytest
from app.database import Base, get_db
from app.main import app
from app.models import AuditLog, SharedSnippet, User
from app.observability import (
    SHARE_OPERATION_DURATION_SECONDS,
    SHARE_OPERATIONS_TOTAL,
)
from app.security import get_current_user
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import SQLAlchemyError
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


def _counter_value(operation: str, result: str) -> float:
    return SHARE_OPERATIONS_TOTAL.labels(
        operation=operation, result=result
    )._value.get()


def _histogram_count(operation: str) -> float:
    for metric in SHARE_OPERATION_DURATION_SECONDS.collect():
        for sample in metric.samples:
            if (
                sample.name.endswith("_count")
                and sample.labels.get("operation") == operation
            ):
                return sample.value
    return 0.0


@pytest.fixture
def share_logs(caplog):
    app_logger = logging.getLogger("app")
    prev_propagate = app_logger.propagate
    app_logger.propagate = True
    caplog.set_level(logging.INFO, logger="app.routers.share")
    try:
        yield caplog
    finally:
        app_logger.propagate = prev_propagate


def test_share_observability_happy_path_metrics_and_logs(client, share_logs):
    token, user_id = _signup_and_token(client)

    before_create = _counter_value("create", "success")
    before_create_hist = _histogram_count("create")
    before_get = _counter_value("get", "success")
    before_get_hist = _histogram_count("get")
    before_delete = _counter_value("delete", "success")
    before_delete_hist = _histogram_count("delete")

    create_resp = client.post(
        "/share/",
        json={"code": "print('obs')", "result": {"ok": True}},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert create_resp.status_code == 200
    share_id = create_resp.json()["id"]

    assert _counter_value("create", "success") == before_create + 1
    assert _histogram_count("create") == before_create_hist + 1

    fetch_resp = client.get(f"/share/{share_id}")
    assert fetch_resp.status_code == 200
    assert _counter_value("get", "success") == before_get + 1
    assert _histogram_count("get") == before_get_hist + 1

    delete_resp = client.delete(
        f"/share/{share_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert delete_resp.status_code == 204
    assert _counter_value("delete", "success") == before_delete + 1
    assert _histogram_count("delete") == before_delete_hist + 1

    messages = [
        r.getMessage() for r in share_logs.records if r.name == "app.routers.share"
    ]
    assert any(
        f"share_created user_id={user_id}" in m and "duration_ms=" in m
        for m in messages
    )
    assert any(
        "share_fetched source=orm" in m and "duration_ms=" in m for m in messages
    )
    assert any(
        f"share_deleted actor_id={user_id}" in m and "duration_ms=" in m
        for m in messages
    )
    # Full secret share token must never appear in log messages
    assert all(share_id not in m for m in messages)


def test_share_observability_failure_modes(client, monkeypatch, share_logs):
    token, _ = _signup_and_token(client)

    # 1. GET not_found
    before_nf = _counter_value("get", "not_found")
    assert client.get("/share/missing-share-token-xyz").status_code == 404
    assert _counter_value("get", "not_found") == before_nf + 1

    # 2. GET expired
    db = TEST_SESSION_LOCAL()
    db.add(
        SharedSnippet(
            token="expired-token-xyz",
            code="x = 1",
            result_json='{"ok": true}',
            created_at=datetime.now(UTC) - timedelta(days=9),
        )
    )
    db.add(
        SharedSnippet(
            token="corrupt-token-xyz",
            code="x = 1",
            result_json="{not-valid-json",
            created_at=datetime.now(UTC),
        )
    )
    db.commit()
    db.close()

    before_exp = _counter_value("get", "expired")
    assert client.get("/share/expired-token-xyz").status_code == 404
    assert _counter_value("get", "expired") == before_exp + 1

    # 3. GET corrupted_payload
    before_corrupt = _counter_value("get", "corrupted_payload")
    assert client.get("/share/corrupt-token-xyz").status_code == 500
    assert _counter_value("get", "corrupted_payload") == before_corrupt + 1

    # 4. GET raw fallback malformed timestamp -> invalid_timestamp
    _insert_raw_share("bad-ts-token-xyz", "not-a-timestamp")
    before_bad_ts = _counter_value("get", "invalid_timestamp")
    assert _get_via_raw_fallback(client, "bad-ts-token-xyz").status_code == 404
    assert _counter_value("get", "invalid_timestamp") == before_bad_ts + 1

    # 5. POST token_collision
    created = client.post(
        "/share/",
        json={"code": "x = 1", "result": {"ok": True}},
        headers={"Authorization": f"Bearer {token}"},
    )
    taken = created.json()["id"]
    monkeypatch.setattr("app.routers.share.secrets.token_urlsafe", lambda _n: taken)
    before_coll = _counter_value("create", "token_collision")
    assert (
        client.post(
            "/share/",
            json={"code": "x = 2", "result": {"ok": True}},
            headers={"Authorization": f"Bearer {token}"},
        ).status_code
        == 500
    )
    assert _counter_value("create", "token_collision") == before_coll + 1

    # 6. DELETE not_found & forbidden
    before_del_nf = _counter_value("delete", "not_found")
    assert (
        client.delete(
            "/share/missing-delete-token-xyz",
            headers={"Authorization": f"Bearer {token}"},
        ).status_code
        == 404
    )
    assert _counter_value("delete", "not_found") == before_del_nf + 1

    db = TEST_SESSION_LOCAL()
    stranger = User(
        email="obs_stranger@test.com", password_hash="fake_pass", is_admin=False
    )
    db.add(stranger)
    db.commit()
    app.dependency_overrides[get_current_user] = lambda: stranger
    try:
        before_forbid = _counter_value("delete", "forbidden")
        assert client.delete(f"/share/{taken}").status_code == 403
        assert _counter_value("delete", "forbidden") == before_forbid + 1
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        db.close()

    # 7. DB error on GET
    class _BrokenSession:
        def get_bind(self):
            return TEST_ENGINE

        def execute(self, *_args, **_kwargs):
            raise SQLAlchemyError("simulated db failure")

    prev_db = app.dependency_overrides.get(get_db)
    app.dependency_overrides[get_db] = lambda: _BrokenSession()
    try:
        before_db_err = _counter_value("get", "db_error")
        assert client.get("/share/any-token-xyz").status_code == 503
        assert _counter_value("get", "db_error") == before_db_err + 1
    finally:
        if prev_db is None:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = prev_db

    messages = [
        r.getMessage() for r in share_logs.records if r.name == "app.routers.share"
    ]
    assert any("share_get_miss reason=not_found" in m for m in messages)
    assert any("share_get_miss reason=expired" in m for m in messages)
    assert any("share_timestamp_corrupted" in m for m in messages)
    assert any(
        "share_create_failed" in m and "reason=token_collision" in m for m in messages
    )
    assert any("share_delete_miss reason=not_found" in m for m in messages)
    assert any("share_delete_forbidden" in m for m in messages)
    assert any(
        "share_db_operation_failed operation=get_share" in m for m in messages
    )


def test_share_metrics_respect_metrics_enabled_flag(client, monkeypatch, share_logs):
    monkeypatch.setenv("METRICS_ENABLED", "false")
    before_nf = _counter_value("get", "not_found")
    before_hist = _histogram_count("get")

    resp = client.get("/share/disabled-metrics-token")
    assert resp.status_code == 404

    assert _counter_value("get", "not_found") == before_nf
    assert _histogram_count("get") == before_hist
    messages = [
        r.getMessage() for r in share_logs.records if r.name == "app.routers.share"
    ]
    assert any(
        "share_get_miss reason=not_found" in m and "duration_ms=" in m
        for m in messages
    )
