"""Regression tests for the scheduler service."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.services.scheduler import (
    JOB_ID,
    _send_weekly_digests,
    start_scheduler,
    stop_scheduler,
)


def test_start_scheduler_registers_weekly_job():
    with patch("app.services.scheduler.scheduler") as mock_scheduler:
        mock_scheduler.get_job.return_value = None

        start_scheduler()

        mock_scheduler.add_job.assert_called_once_with(
            _send_weekly_digests,
            trigger="cron",
            day_of_week="sun",
            hour=8,
            minute=0,
            id=JOB_ID,
            replace_existing=True,
        )

        mock_scheduler.start.assert_called_once()


def test_start_scheduler_prevents_duplicate_job():
    with patch("app.services.scheduler.scheduler") as mock_scheduler:
        mock_scheduler.get_job.return_value = object()

        start_scheduler()

        mock_scheduler.get_job.assert_called_once_with(JOB_ID)
        mock_scheduler.add_job.assert_not_called()
        mock_scheduler.start.assert_not_called()


def test_stop_scheduler_when_running():
    with patch("app.services.scheduler.scheduler") as mock_scheduler:
        mock_scheduler.running = True

        stop_scheduler()

        mock_scheduler.shutdown.assert_called_once_with(wait=False)


def test_stop_scheduler_when_not_running():
    with patch("app.services.scheduler.scheduler") as mock_scheduler:
        mock_scheduler.running = False

        stop_scheduler()

        mock_scheduler.shutdown.assert_not_called()


def test_successful_digest_updates_last_sent_at():
    sub = SimpleNamespace(
        email="test@example.com",
        unsubscribe_token="token123",
        last_sent_at=None,
    )

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.all.return_value = [sub]

    with (
        patch("app.services.scheduler.settings") as settings,
        patch("app.services.scheduler.SessionLocal", return_value=mock_db),
        patch(
            "app.services.scheduler.compute_subscriber_stats",
            return_value={"email": sub.email},
        ),
        patch("app.services.scheduler.send_digest", return_value=True),
    ):
        settings.digest_enabled = True
        _send_weekly_digests()

    assert sub.last_sent_at is not None
    mock_db.commit.assert_called_once()
    mock_db.close.assert_called_once()

    def test_successful_digest_updates_last_sent_at():
        sub = SimpleNamespace(
            email="test@example.com",
            unsubscribe_token="token123",
            last_sent_at=None,
        )

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.all.return_value = [sub]

    with (
        patch("app.services.scheduler.settings") as settings,
        patch("app.services.scheduler.SessionLocal", return_value=mock_db),
        patch(
            "app.services.scheduler.compute_subscriber_stats",
            return_value={"email": sub.email},
        ),
        patch("app.services.scheduler.send_digest", return_value=True),
    ):
        settings.digest_enabled = True
        _send_weekly_digests()

    assert sub.last_sent_at is not None
    mock_db.commit.assert_called_once()
    mock_db.close.assert_called_once()


def test_failed_digest_does_not_update_last_sent_at():
    sub = SimpleNamespace(
        email="test@example.com",
        unsubscribe_token="token123",
        last_sent_at=None,
    )

    mock_db = MagicMock()
    mock_db.query.return_value.filter.return_value.all.return_value = [sub]

    with (
        patch("app.services.scheduler.settings") as settings,
        patch("app.services.scheduler.SessionLocal", return_value=mock_db),
        patch(
            "app.services.scheduler.compute_subscriber_stats",
            return_value={"email": sub.email},
        ),
        patch("app.services.scheduler.send_digest", return_value=False),
    ):
        settings.digest_enabled = True
        _send_weekly_digests()

    assert sub.last_sent_at is None
    mock_db.close.assert_called_once()
