"""Tests verifying scheduler service increments observability counters."""

from __future__ import annotations

import logging
import smtplib
from unittest.mock import MagicMock, patch

import pytest
from app import observability
from app.database import Base
from app.models import DigestSubscription
from app.services import scheduler
from app.services.scheduler import _send_weekly_digests
from app.services.user_deletion import UserDataFinalEraseResult
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

TEST_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TEST_SESSION_LOCAL = sessionmaker(bind=TEST_ENGINE)


@pytest.fixture(autouse=True)
def setup_db():
    Base.metadata.create_all(TEST_ENGINE)
    yield
    Base.metadata.drop_all(TEST_ENGINE)


def _counter_value(counter, **labels) -> float:
    if labels:
        return counter.labels(**labels)._value.get()
    return counter._value.get()


def test_digest_skipped_when_disabled():
    before = _counter_value(observability.DIGEST_JOBS_TOTAL, result="skipped")

    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = False
        _send_weekly_digests()

    after = _counter_value(observability.DIGEST_JOBS_TOTAL, result="skipped")
    assert after == before + 1


def test_digest_no_subscribers_increments_counter():
    before = _counter_value(observability.DIGEST_JOBS_TOTAL, result="no_subscribers")

    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = True
        with patch(
            "app.services.scheduler.SessionLocal", return_value=TEST_SESSION_LOCAL()
        ):
            _send_weekly_digests()

    after = _counter_value(observability.DIGEST_JOBS_TOTAL, result="no_subscribers")
    assert after == before + 1


def test_digest_success_increments_counter():
    db = TEST_SESSION_LOCAL()
    sub = DigestSubscription(
        email="test@example.com",
        is_active=True,
        unsubscribe_token="token123",
    )
    db.add(sub)
    db.commit()

    before_jobs = _counter_value(observability.DIGEST_JOBS_TOTAL, result="success")
    before_sent = _counter_value(observability.DIGEST_EMAILS_SENT_TOTAL)

    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = True
        with patch("app.services.scheduler.SessionLocal", return_value=db):
            with patch(
                "app.services.scheduler.compute_subscriber_stats",
                return_value={"email": "test@example.com"},
            ):
                with patch("app.services.scheduler.send_digest", return_value=True):
                    _send_weekly_digests()

    after_jobs = _counter_value(observability.DIGEST_JOBS_TOTAL, result="success")
    after_sent = _counter_value(observability.DIGEST_EMAILS_SENT_TOTAL)
    assert after_jobs == before_jobs + 1
    assert after_sent == before_sent + 1
    db.close()


def test_digest_failure_increments_failed_counter():
    db = TEST_SESSION_LOCAL()
    sub = DigestSubscription(
        email="fail@example.com",
        is_active=True,
        unsubscribe_token="token456",
    )
    db.add(sub)
    db.commit()

    before_failed = _counter_value(observability.DIGEST_EMAILS_FAILED_TOTAL)

    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = True
        with patch("app.services.scheduler.SessionLocal", return_value=db):
            with patch(
                "app.services.scheduler.compute_subscriber_stats",
                return_value={"email": "fail@example.com"},
            ):
                with patch("app.services.scheduler.send_digest", return_value=False):
                    _send_weekly_digests()

    after_failed = _counter_value(observability.DIGEST_EMAILS_FAILED_TOTAL)
    assert after_failed == before_failed + 1
    db.close()


def test_digest_error_increments_error_counter():
    before = _counter_value(observability.DIGEST_JOBS_TOTAL, result="error")

    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = True
        mock_db = MagicMock()
        mock_db.query.side_effect = Exception("DB exploded")
        with patch("app.services.scheduler.SessionLocal", return_value=mock_db):
            _send_weekly_digests()

    after = _counter_value(observability.DIGEST_JOBS_TOTAL, result="error")
    assert after == before + 1


def test_disabled_digest_records_timing_without_opening_session(monkeypatch):
    monkeypatch.setattr(scheduler.settings, "digest_enabled", False)
    with (
        patch.object(scheduler, "SessionLocal") as session,
        patch.object(scheduler.DIGEST_LAST_RUN_TIMESTAMP, "set") as timestamp,
        patch.object(scheduler.DIGEST_JOB_DURATION_SECONDS, "observe") as duration,
    ):
        _send_weekly_digests()

    session.assert_not_called()
    timestamp.assert_called_once()
    duration.assert_called_once()


def test_digest_skips_invalid_subscribers():
    db = TEST_SESSION_LOCAL()

    sub1 = DigestSubscription(
        email="bad-email-without-at-sign",
        is_active=True,
        unsubscribe_token="token123",
    )

    sub2 = DigestSubscription(
        email="good@example.com",
        is_active=True,
        unsubscribe_token="",
    )

    db.add(sub1)
    db.add(sub2)
    db.commit()

    # Check how many emails have been sent before we run the test
    before_sent = _counter_value(observability.DIGEST_EMAILS_SENT_TOTAL)

    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = True
        with patch("app.services.scheduler.SessionLocal", return_value=db):
            _send_weekly_digests()

    after_sent = _counter_value(observability.DIGEST_EMAILS_SENT_TOTAL)

    assert after_sent == before_sent
    db.close()


def _add_subs(db, *emails):
    for index, email in enumerate(emails):
        db.add(
            DigestSubscription(
                email=email, is_active=True, unsubscribe_token=f"token-{index}"
            )
        )
    db.commit()


def _run_with(db, send_digest_mock):
    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = True
        with patch("app.services.scheduler.SessionLocal", return_value=db):
            with patch(
                "app.services.scheduler.compute_subscriber_stats",
                side_effect=lambda _db, email: {"email": email},
            ):
                with patch("app.services.scheduler.send_digest", send_digest_mock):
                    return _send_weekly_digests()


def test_run_result_has_one_stable_shape_for_every_outcome():
    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = False
        skipped = _send_weekly_digests()

    mock_db = MagicMock()
    mock_db.query.side_effect = Exception("DB exploded")
    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = True
        with patch("app.services.scheduler.SessionLocal", return_value=mock_db):
            errored = _send_weekly_digests()

    assert skipped.status == "skipped"
    assert errored.status == "error"
    assert set(vars(skipped)) == set(vars(errored))


def test_one_failing_subscriber_does_not_stop_the_run():
    db = TEST_SESSION_LOCAL()
    _add_subs(db, "a@example.com", "b@example.com", "c@example.com")
    before_sent = _counter_value(observability.DIGEST_EMAILS_SENT_TOTAL)
    before_failed = _counter_value(observability.DIGEST_EMAILS_FAILED_TOTAL)

    def flaky(stats, _token):
        if stats["email"] == "b@example.com":
            raise TimeoutError("smtp timed out talking to 10.0.0.5")
        return True

    result = _run_with(db, MagicMock(side_effect=flaky))

    assert result.status == "success"
    assert (result.total, result.sent, result.failed) == (3, 2, 1)
    assert result.failures == {"delivery_timeout": 1}
    assert _counter_value(observability.DIGEST_EMAILS_SENT_TOTAL) == before_sent + 2
    assert _counter_value(observability.DIGEST_EMAILS_FAILED_TOTAL) == before_failed + 1
    db.close()


def test_provider_errors_are_classified():
    db = TEST_SESSION_LOCAL()
    _add_subs(db, "a@example.com")
    result = _run_with(
        db, MagicMock(side_effect=smtplib.SMTPAuthenticationError(535, b"bad creds"))
    )
    assert result.failures == {"delivery_provider_error": 1}
    db.close()


def test_logs_use_subscriber_id_and_never_email_or_error_text(caplog):
    db = TEST_SESSION_LOCAL()
    _add_subs(db, "secret.person@example.com")
    with caplog.at_level(logging.INFO, logger="app.services.scheduler"):
        _run_with(db, MagicMock(side_effect=RuntimeError("password=hunter2")))

    assert "reason=delivery_error" in caplog.text
    assert "subscriber_id=" in caplog.text
    assert "secret.person@example.com" not in caplog.text
    assert "hunter2" not in caplog.text
    db.close()


def test_invalid_subscriber_log_does_not_contain_email(caplog):
    db = TEST_SESSION_LOCAL()
    _add_subs(db, "not-an-email")
    with caplog.at_level(logging.WARNING, logger="app.services.scheduler"):
        result = _run_with(db, MagicMock(return_value=True))

    assert result.skipped == 1
    assert "reason=invalid_email" in caplog.text
    assert "not-an-email" not in caplog.text
    db.close()


def test_stats_failure_is_isolated_and_counted():
    db = TEST_SESSION_LOCAL()
    _add_subs(db, "a@example.com", "b@example.com")

    def stats(_db, email):
        if email == "a@example.com":
            raise ValueError("bad stored json")
        return {"email": email}

    with patch("app.services.scheduler.settings") as mock_settings:
        mock_settings.digest_enabled = True
        with patch("app.services.scheduler.SessionLocal", return_value=db):
            with patch("app.services.scheduler.compute_subscriber_stats", stats):
                with patch("app.services.scheduler.send_digest", return_value=True):
                    result = _send_weekly_digests()

    assert result.sent == 1
    assert result.failures == {"stats_error": 1}
    db.close()


def test_commit_failure_is_recorded_and_run_continues():
    from sqlalchemy.exc import OperationalError

    db = TEST_SESSION_LOCAL()
    _add_subs(db, "a@example.com", "b@example.com")
    real_commit = db.commit
    calls = {"n": 0}

    def commit_once_failing():
        calls["n"] += 1
        if calls["n"] == 1:
            raise OperationalError("COMMIT", {}, Exception("disk I/O error"))
        return real_commit()

    with patch.object(db, "commit", side_effect=commit_once_failing):
        result = _run_with(db, MagicMock(return_value=True))

    assert result.sent == 2
    assert result.failures == {"persistence_error": 1}
    db.close()


@pytest.mark.parametrize("users_erased", [0, 1, None], ids=["empty", "erased", "error"])
def test_erase_records_one_outcome_and_closes_session(users_erased):
    counter = observability.ERASE_JOBS_TOTAL
    success = _counter_value(counter, result="success")
    error = _counter_value(counter, result="error")
    with (
        patch.object(scheduler, "SessionLocal") as session,
        patch.object(scheduler, "erase_expired_user_data") as erase,
        patch.object(scheduler, "time") as clock,
        patch.object(scheduler.ERASE_LAST_RUN_TIMESTAMP, "set") as timestamp,
        patch.object(scheduler.ERASE_JOB_DURATION_SECONDS, "observe") as duration,
    ):
        clock.perf_counter.side_effect = [10, 10.25]
        clock.time.return_value = 1700000000
        if users_erased is None:
            erase.side_effect = RuntimeError("erasure failed")
        else:
            erase.return_value = UserDataFinalEraseResult(users_erased, 0, 0, 0)
        scheduler._erase_expired_accounts()

    db = session.return_value
    erase.assert_called_once_with(db)
    db.close.assert_called_once_with()
    timestamp.assert_called_once_with(1700000000)
    duration.assert_called_once_with(0.25)
    if users_erased is None:
        db.rollback.assert_called_once_with()
    else:
        db.rollback.assert_not_called()
    assert _counter_value(counter, result="success") == success + (
        users_erased is not None
    )
    assert _counter_value(counter, result="error") == error + (users_erased is None)


@pytest.mark.parametrize(
    "job, prefix",
    [
        (scheduler._erase_expired_accounts, "ERASE"),
        (_send_weekly_digests, "DIGEST"),
    ],
)
def test_session_failure_records_error_and_propagates(job, prefix, monkeypatch):
    monkeypatch.setattr(scheduler.settings, "digest_enabled", True)
    with (
        patch.object(
            scheduler, "SessionLocal", side_effect=RuntimeError("DB unavailable")
        ),
        patch.object(scheduler, "erase_expired_user_data") as erase,
        patch.object(scheduler, f"{prefix}_JOBS_TOTAL") as jobs,
        patch.object(scheduler, f"{prefix}_JOB_DURATION_SECONDS") as duration,
        patch.object(scheduler, f"{prefix}_LAST_RUN_TIMESTAMP") as timestamp,
    ):
        with pytest.raises(RuntimeError, match="DB unavailable"):
            job()

    erase.assert_not_called()
    jobs.labels.assert_called_once_with(result="error")
    jobs.labels.return_value.inc.assert_called_once_with()
    duration.observe.assert_called_once()
    timestamp.set.assert_called_once()


@pytest.mark.parametrize(
    "job, job_id, failure_event",
    [
        (scheduler._send_weekly_digests, "weekly_digest", "digest_job_failed"),
        (
            scheduler._erase_expired_accounts,
            "erase_expired_accounts",
            "erase_job_failed",
        ),
    ],
)
def test_rollback_failure_preserves_original_error_and_closes_session(
    job, job_id, failure_event, monkeypatch, caplog
):
    monkeypatch.setattr(scheduler.settings, "digest_enabled", True)
    db = MagicMock()
    original = RuntimeError("job failed")
    db.query.side_effect = original
    db.rollback.side_effect = RuntimeError("rollback failed")
    with (
        patch.object(scheduler, "SessionLocal", return_value=db),
        patch.object(scheduler, "erase_expired_user_data", side_effect=original),
        caplog.at_level(logging.WARNING, logger=scheduler.log.name),
    ):
        result = job()

    db.rollback.assert_called_once_with()
    db.close.assert_called_once_with()
    assert f"event=rollback_failed job={job_id}" in caplog.messages
    assert any(
        f"event={failure_event}" in record.getMessage()
        and record.exc_info
        and record.exc_info[1] is original
        for record in caplog.records
    )
    if job_id == "weekly_digest":
        assert result == scheduler.DigestRunResult(status="error")
    else:
        assert result is None
