"""Validation tests for the audit logging service (#1296)."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from app.services.audit import (
    MAX_ACTION_LENGTH,
    MAX_DETAILS_JSON_BYTES,
    MAX_TARGET_ID_LENGTH,
    MAX_TARGET_TYPE_LENGTH,
    REDACTED,
    record_audit,
)


def _make_actor(actor_id: int = 1, email: str = "admin@example.com"):
    return SimpleNamespace(id=actor_id, email=email)


def _make_db() -> MagicMock:
    return MagicMock()


class TestRecordAuditValidation:
    def test_valid_minimal_and_full_payloads(self):
        db = _make_db()
        entry = record_audit(
            db,
            actor=_make_actor(),
            action="  role.update  ",
            target_type="user",
            target_id=42,
            details={"old_role": "user", "api_key": "secret-123"},
            ip_address="203.0.113.10",
        )
        assert entry.action == "role.update"
        assert entry.target_type == "user"
        assert entry.target_id == "42"
        assert entry.ip_address == "203.0.113.10"
        assert REDACTED in entry.details
        assert "secret-123" not in entry.details
        db.add.assert_called_once()
        db.flush.assert_called_once()

    def test_accepts_ipv6_address(self):
        db = _make_db()
        entry = record_audit(
            db,
            actor=_make_actor(),
            action="share.create",
            ip_address="2001:db8::1",
        )
        assert entry.ip_address == "2001:db8::1"

    def test_rejects_missing_db_or_actor_fields(self):
        with pytest.raises(ValueError, match="db session"):
            record_audit(None, actor=_make_actor(), action="user.delete")

        db = _make_db()
        with pytest.raises(ValueError, match="actor is required"):
            record_audit(db, actor=None, action="user.delete")

        with pytest.raises(ValueError, match="actor.id"):
            record_audit(db, actor=_make_actor(actor_id=None), action="user.delete")

        with pytest.raises(ValueError, match="actor.email"):
            record_audit(db, actor=_make_actor(email="   "), action="user.delete")

    @pytest.mark.parametrize("bad_action", ["", "   ", None, 123])
    def test_rejects_missing_or_malformed_action(self, bad_action):
        db = _make_db()
        with pytest.raises(ValueError, match="action"):
            record_audit(db, actor=_make_actor(), action=bad_action)
        db.add.assert_not_called()

    def test_rejects_action_exceeding_max_length(self):
        db = _make_db()
        with pytest.raises(ValueError, match="at most"):
            record_audit(db, actor=_make_actor(), action="a" * (MAX_ACTION_LENGTH + 1))

    def test_rejects_target_type_boundary_and_blank(self):
        db = _make_db()
        with pytest.raises(ValueError, match="target_type"):
            record_audit(db, actor=_make_actor(), action="test", target_type="  ")
        with pytest.raises(ValueError, match="at most"):
            record_audit(
                db,
                actor=_make_actor(),
                action="test",
                target_type="t" * (MAX_TARGET_TYPE_LENGTH + 1),
            )

    @pytest.mark.parametrize("bad_id", ["", "  ", True, [], {}])
    def test_rejects_malformed_target_id(self, bad_id):
        db = _make_db()
        with pytest.raises(ValueError, match="target_id"):
            record_audit(db, actor=_make_actor(), action="test", target_id=bad_id)

    def test_rejects_target_id_exceeding_max_length(self):
        db = _make_db()
        with pytest.raises(ValueError, match="at most"):
            record_audit(
                db,
                actor=_make_actor(),
                action="test",
                target_id="x" * (MAX_TARGET_ID_LENGTH + 1),
            )

    @pytest.mark.parametrize("bad_ip", ["", "   ", "not-an-ip", "999.999.999.999", 123])
    def test_rejects_malformed_ip_address(self, bad_ip):
        db = _make_db()
        with pytest.raises(ValueError, match="ip_address"):
            record_audit(db, actor=_make_actor(), action="test", ip_address=bad_ip)

    def test_rejects_non_dict_or_non_serializable_details(self):
        db = _make_db()
        with pytest.raises(ValueError, match="details must be a dictionary"):
            record_audit(db, actor=_make_actor(), action="test", details=["bad"])

        with pytest.raises(ValueError, match="JSON-serializable"):
            record_audit(
                db, actor=_make_actor(), action="test", details={"bad": {1, 2}}
            )

        with pytest.raises(ValueError, match="JSON-serializable"):
            record_audit(
                db, actor=_make_actor(), action="test", details={"n": float("nan")}
            )

    def test_rejects_oversized_details_payload(self):
        db = _make_db()
        with pytest.raises(ValueError, match="bytes"):
            record_audit(
                db,
                actor=_make_actor(),
                action="test",
                details={"blob": "a" * (MAX_DETAILS_JSON_BYTES + 1)},
            )
