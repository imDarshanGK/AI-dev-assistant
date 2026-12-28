"""Regression tests for the collaboration WebSocket router (issue #1334)."""

from urllib.parse import quote

import pytest
from anyio.from_thread import start_blocking_portal
from app.main import app
from app.observability import (
    COLLABORATION_ACTIVE_CONNECTIONS,
    COLLABORATION_ACTIVE_ROOMS,
)
from app.routers.collaboration import CollaborationManager, _reply_error, manager
from fastapi.testclient import TestClient

client = TestClient(app)


@pytest.fixture(scope="module", autouse=True)
def shared_websocket_loop():
    # Cross-client sends must wake receivers on the same event loop.
    with start_blocking_portal() as portal:
        client.portal = portal
        try:
            yield
        finally:
            client.portal = None


@pytest.fixture(autouse=True)
def clean_rooms():
    manager.reset()
    yield
    manager.reset()


def _connect(session_id, name=None):
    url = f"/collaboration/ws/{quote(session_id, safe='')}"
    if name is not None:
        url += f"?name={quote(name, safe='')}"
    return client.websocket_connect(url)


def _join(websocket):
    """Consume the two join messages and return the session state."""
    state = websocket.receive_json()
    assert state["type"] == "session_state"
    assert websocket.receive_json()["type"] == "presence_update"
    return state


def _assert_nothing_pending(websocket):
    """A pong arriving next proves no other message was queued before it."""
    websocket.send_json({"type": "ping"})
    assert websocket.receive_json() == {"type": "pong"}


def _gauge(metric):
    return metric.collect()[0].samples[0].value


def test_valid_websocket_connection_and_routing():
    with _connect("room123", "Bhagyashri") as websocket:
        state = _join(websocket)

        assert state["sessionId"] == "room123"
        assert [user["name"] for user in state["users"]] == ["Bhagyashri"]
        assert state["users"][0]["id"] == state["clientId"]


def test_session_isolation_and_concurrent_sessions():
    with _connect("roomA", "UserA") as ws_a, _connect("roomB", "UserB") as ws_b:
        _join(ws_a)
        _join(ws_b)

        ws_a.send_json({"type": "code_update", "code": "secret = 1"})
        assert ws_a.receive_json()["type"] == "code_update"
        ws_a.send_json({"type": "comment_added", "text": "only for room A"})
        assert ws_a.receive_json()["type"] == "comment_added"

        _assert_nothing_pending(ws_b)
        room_b = manager.rooms["roomB"]
        assert (room_b.code, room_b.version, room_b.comments) == ("", 0, [])


def test_missing_name_query_parameter():
    with _connect("room123") as websocket:
        state = _join(websocket)

        assert state["users"][0]["name"] == "Anonymous"


def test_session_id_with_special_characters():
    # "#" and "?" must be percent-encoded, otherwise they cut the URL short.
    session_id = "crazy room-@#$%?"

    with _connect(session_id, "Bhagyashri") as websocket:
        state = _join(websocket)

        assert state["sessionId"] == session_id
        assert state["users"][0]["name"] == "Bhagyashri"


@pytest.mark.parametrize(
    ("name", "expected"),
    [("  Alice  ", "Alice"), ("A" * 40, "A" * 40)],
    ids=["surrounding-whitespace", "max-length"],
)
def test_display_name_edges(name, expected):
    with _connect("names", name) as websocket:
        assert _join(websocket)["users"][0]["name"] == expected


def test_session_lifecycle_late_joiner_and_cleanup():
    """Integration: state is shared, outlives one leaver, then is discarded."""
    cursor = {"line": 2, "column": 3, "selectionStart": 4, "selectionEnd": 9}

    with _connect("lifecycle", "Alice") as alice:
        alice_id = _join(alice)["clientId"]
        alice.send_json({"type": "code_update", "code": "x = 1", "language": "python"})
        alice.receive_json()
        alice.send_json({"type": "comment_added", "line": 1, "text": "check x"})
        alice.receive_json()
        alice.send_json({"type": "cursor_update", "cursor": cursor})
        _assert_nothing_pending(alice)

        with _connect("lifecycle", "Bob") as bob:
            state = _join(bob)
            assert alice.receive_json()["type"] == "presence_update"

            assert (state["code"], state["language"], state["version"]) == (
                "x = 1",
                "python",
                1,
            )
            assert [c["text"] for c in state["comments"]] == ["check x"]
            users = {user["id"]: user for user in state["users"]}
            assert users[alice_id]["cursor"] == cursor

        left = alice.receive_json()
        assert left["type"] == "presence_update"
        assert [user["id"] for user in left["users"]] == [alice_id]
        assert manager.rooms["lifecycle"].code == "x = 1"

    with _connect("lifecycle", "Carol") as carol:
        state = _join(carol)
        assert (state["code"], state["version"], state["comments"]) == ("", 0, [])


def test_stale_client_can_resubmit_with_the_synced_version():
    with _connect("resync", "Alice") as alice:
        _join(alice)
        alice.send_json({"type": "code_update", "code": "first", "version": 0})
        alice.receive_json()

        alice.send_json({"type": "code_update", "code": "stale", "version": 0})
        sync = alice.receive_json()
        assert sync["type"] == "sync_required"

        alice.send_json(
            {"type": "code_update", "code": "merged", "version": sync["version"]}
        )
        update = alice.receive_json()

        assert (update["type"], update["code"], update["version"]) == (
            "code_update",
            "merged",
            2,
        )


def test_client_cannot_spoof_identity():
    with _connect("spoof", "Mallory") as websocket:
        client_id = _join(websocket)["clientId"]
        forged = {"senderId": "alice", "authorId": "alice", "author": "Alice"}

        websocket.send_json({"type": "code_update", "code": "x", **forged})
        assert websocket.receive_json()["senderId"] == client_id

        websocket.send_json({"type": "comment_added", "text": "hi", **forged})
        comment = websocket.receive_json()["comment"]
        assert comment["authorId"] == client_id
        assert comment["author"] == "Mallory"


# Python's JSON parser accepts these, so the router has to reject them itself.
@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_non_finite_numbers_are_rejected(number):
    with _connect("non-finite", "Alice") as websocket:
        _join(websocket)

        websocket.send_text(
            f'{{"type": "code_update", "code": "x", "version": {number}}}'
        )

        assert websocket.receive_json() == {
            "type": "error",
            "detail": "version must be an integer",
        }
        assert manager.rooms["non-finite"].version == 0
        _assert_nothing_pending(websocket)


class _FakeSocket:
    async def accept(self):
        return None

    async def send_json(self, message):
        return None


@pytest.mark.asyncio
async def test_repeated_disconnect_does_not_skew_metrics():
    local = CollaborationManager()
    connections = _gauge(COLLABORATION_ACTIVE_CONNECTIONS)
    rooms = _gauge(COLLABORATION_ACTIVE_ROOMS)
    alice = await local.connect("twice", _FakeSocket(), "Alice")
    await local.connect("twice", _FakeSocket(), "Bob")

    await local.disconnect("twice", alice)
    await local.disconnect("twice", alice)
    await local.disconnect("missing-room", alice)

    assert _gauge(COLLABORATION_ACTIVE_CONNECTIONS) == connections + 1
    assert _gauge(COLLABORATION_ACTIVE_ROOMS) == rooms + 1
    assert "missing-room" not in local.rooms

    local.reset()
    assert _gauge(COLLABORATION_ACTIVE_CONNECTIONS) == connections
    assert _gauge(COLLABORATION_ACTIVE_ROOMS) == rooms


@pytest.mark.asyncio
async def test_error_reply_gives_up_when_send_and_close_both_fail():
    class _DeadSocket:
        def __init__(self):
            self.close_calls = 0

        async def send_json(self, message):
            raise RuntimeError("send failed")

        async def close(self, code):
            self.close_calls += 1
            raise RuntimeError("close failed")

    socket = _DeadSocket()

    assert await _reply_error(socket, "boom") is False
    assert socket.close_calls == 1
