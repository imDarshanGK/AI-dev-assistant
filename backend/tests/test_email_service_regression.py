from datetime import datetime, timezone

import pytest
from app.database import Base
from app.models import QueryHistory, User
from app.services.email_service import (
    _build_html,
    _build_text,
    _most_common_bug,
    _parse_score,
    compute_subscriber_stats,
    send_digest,
)
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)

TestingSessionLocal = sessionmaker(bind=TEST_ENGINE)


@pytest.fixture
def db():
    Base.metadata.create_all(bind=TEST_ENGINE)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=TEST_ENGINE)


def test_parse_score_valid_json():
    result = '{"suggestions": {"overall_score": 85}}'

    assert _parse_score(result) == 85


def test_parse_score_invalid_json():
    result = "invalid json"

    assert _parse_score(result) is None


def test_parse_score_missing_suggestions():
    result = '{"other": "value"}'

    assert _parse_score(result) is None


def test_parse_score_missing_overall_score():
    result = '{"suggestions": {}}'

    assert _parse_score(result) is None


def test_most_common_bug_returns_most_frequent_type():
    issues = [
        {"type": "SyntaxError"},
        {"type": "TypeError"},
        {"type": "SyntaxError"},
    ]

    assert _most_common_bug(issues) == "SyntaxError"


def test_most_common_bug_empty_list():
    assert _most_common_bug([]) is None


def test_most_common_bug_without_type():
    issues = [
        {"message": "Something went wrong"},
        {"message": "Another error"},
    ]

    assert _most_common_bug(issues) is None


def test_build_html_includes_subscriber_details():
    stats = {
        "email": "test@example.com",
        "total_analyses": 5,
        "languages": ["Python", "Java"],
        "avg_score": 85,
        "prev_avg": 80,
        "improvement": 6,
        "trend": "up",
        "top_bug": "SyntaxError",
        "total_issues": 3,
        "week_start": "Dec 13",
        "week_end": "Dec 20, 2026",
    }

    html = _build_html(stats, "https://example.com/unsubscribe")

    assert "test@example.com" in html
    assert "Python, Java" in html
    assert "85/100" in html
    assert "SyntaxError" in html
    assert "https://example.com/unsubscribe" in html


def test_build_html_omits_optional_score_and_bug():
    stats = {
        "email": "test@example.com",
        "total_analyses": 2,
        "languages": ["Python"],
        "avg_score": None,
        "prev_avg": None,
        "improvement": None,
        "trend": "stable",
        "top_bug": None,
        "total_issues": 0,
        "week_start": "Dec 13",
        "week_end": "Dec 20, 2026",
    }

    html = _build_html(stats, "https://example.com/unsubscribe")

    assert "Average Score" not in html
    assert "Most Common Bug" not in html


def test_build_text_includes_subscriber_details():
    stats = {
        "email": "test@example.com",
        "total_analyses": 5,
        "languages": ["Python", "Java"],
        "avg_score": 85,
        "prev_avg": 80,
        "improvement": 6,
        "trend": "up",
        "top_bug": "SyntaxError",
        "total_issues": 3,
        "week_start": "Dec 13",
        "week_end": "Dec 20, 2026",
    }

    text = _build_text(stats, "https://example.com/unsubscribe")

    assert "Python, Java" in text
    assert "85" in text
    assert "SyntaxError" in text
    assert "https://example.com/unsubscribe" in text


def test_build_text_omits_optional_score_and_bug():
    stats = {
        "email": "test@example.com",
        "total_analyses": 2,
        "languages": ["Python"],
        "avg_score": None,
        "prev_avg": None,
        "improvement": None,
        "trend": "stable",
        "top_bug": None,
        "total_issues": 0,
        "week_start": "Dec 13",
        "week_end": "Dec 20, 2026",
    }

    text = _build_text(stats, "https://example.com/unsubscribe")

    assert "Average Score" not in text
    assert "Most Common Bug" not in text


def test_compute_stats_returns_none_for_unknown_user(db):
    result = compute_subscriber_stats(db, "unknown@example.com")
    assert result is None


def test_compute_stats_returns_none_without_recent_history(db):
    user = User(
        email="test@example.com",
        password_hash="test_hash",
    )
    db.add(user)
    db.commit()

    result = compute_subscriber_stats(db, "test@example.com")
    assert result is None


def test_compute_stats_returns_correct_subscriber_stats(db):
    user = User(
        email="test@example.com",
        password_hash="test_hash",
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    history = QueryHistory(
        user_id=user.id,
        action="analyze",
        code="print('hello')",
        result_json="""{
            "explanation": {"language": "Python"},
            "suggestions": {"overall_score": 90},
            "debugging": {
                "issues": [
                    {"type": "SyntaxError"},
                    {"type": "SyntaxError"},
                    {"type": "TypeError"}
                ]
            }
        }""",
        created_at=datetime.now(timezone.utc),
    )

    db.add(history)
    db.commit()

    result = compute_subscriber_stats(db, "test@example.com")

    assert result is not None
    assert result["total_analyses"] == 1
    assert result["languages"] == ["Python"]
    assert result["avg_score"] == 90
    assert result["top_bug"] == "SyntaxError"
    assert result["total_issues"] == 3
    assert result["trend"] == "stable"

@pytest.mark.parametrize("bad_email", ["", "   ", "not-an-email", "a@b", "user@example.com\r\nBcc:evil@x.com", "a" * 250 + "@x.com", None])
def test_compute_stats_rejects_invalid_email(db, bad_email):
    assert compute_subscriber_stats(db, bad_email) is None


def test_send_digest_rejects_missing_or_invalid_payload(monkeypatch):
    from app.services import email_service

    monkeypatch.setattr(email_service.settings, "digest_enabled", True)
    monkeypatch.setattr(email_service.settings, "smtp_host", "smtp.example.com")

    valid_stats = {
        "email": "test@example.com",
        "total_analyses": 2,
        "languages": ["Python"],
        "avg_score": 80,
        "top_bug": None,
        "total_issues": 1,
        "week_start": "Dec 13",
        "week_end": "Dec 20, 2026",
    }

    # Missing/non-dict stats
    assert send_digest(None, "valid-token") is False
    assert send_digest({}, "valid-token") is False

    # Missing required key
    missing_email = dict(valid_stats)
    missing_email.pop("email")
    assert send_digest(missing_email, "valid-token") is False

    # Malformed email / header injection
    bad_email_stats = {**valid_stats, "email": "bad\r\nheader@example.com"}
    assert send_digest(bad_email_stats, "valid-token") is False

    # Negative count / wrong types (boundary cases)
    assert send_digest({**valid_stats, "total_analyses": -1}, "valid-token") is False
    assert send_digest({**valid_stats, "total_issues": -1}, "valid-token") is False
    assert send_digest({**valid_stats, "languages": "Python"}, "valid-token") is False

    # Invalid / oversized unsubscribe token
    assert send_digest(valid_stats, "") is False
    assert send_digest(valid_stats, "   ") is False
    assert send_digest(valid_stats, "a" * 300) is False

def _add_history(db, user, result_json):
    db.add(
        QueryHistory(
            user_id=user.id,
            action="analyze",
            code="x = 1",
            result_json=result_json,
            created_at=datetime.now(timezone.utc),
        )
    )
    db.commit()


def test_compute_stats_skips_malformed_rows_instead_of_raising(db, caplog):
    user = User(email="test@example.com", password_hash="test_hash")
    db.add(user)
    db.commit()
    db.refresh(user)

    _add_history(db, user, "not json")
    _add_history(db, user, "[1, 2, 3]")
    _add_history(db, user, "null")
    _add_history(db, user, '{"suggestions": {"overall_score": "high"}}')
    _add_history(db, user, '{"debugging": {"issues": "none"}}')
    _add_history(
        db,
        user,
        '{"explanation": {"language": "Go"}, "suggestions": {"overall_score": 80}, '
        '"debugging": {"issues": [{"type": "TypeError"}, "junk"]}}',
    )

    with caplog.at_level("WARNING", logger="app.services.email_service"):
        result = compute_subscriber_stats(db, "test@example.com")

    assert result is not None
    assert result["total_analyses"] == 6
    assert result["languages"] == ["Go"]
    assert result["avg_score"] == 80
    assert result["total_issues"] == 1
    assert "event=digest_stats_rows_skipped" in caplog.text
    assert "test@example.com" not in caplog.text
