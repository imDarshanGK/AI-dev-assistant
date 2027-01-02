"""APScheduler integration - weekly Sunday digest dispatch."""

from __future__ import annotations

import logging
import smtplib
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from apscheduler.schedulers.background import BackgroundScheduler
from prometheus_client import Gauge, Histogram
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..config import settings
from ..database import SessionLocal
from ..models import DigestSubscription
from ..observability import (
    DIGEST_EMAILS_FAILED_TOTAL,
    DIGEST_EMAILS_SENT_TOTAL,
    DIGEST_JOB_DURATION_SECONDS,
    DIGEST_JOBS_TOTAL,
    DIGEST_LAST_RUN_TIMESTAMP,
    ERASE_JOB_DURATION_SECONDS,
    ERASE_JOBS_TOTAL,
    ERASE_LAST_RUN_TIMESTAMP,
)
from .email_service import compute_subscriber_stats, send_digest
from .user_deletion import erase_expired_user_data

log = logging.getLogger(__name__)
scheduler = BackgroundScheduler(daemon=True)
JOB_ID = "weekly_digest"
ERASE_JOB_ID = "erase_expired_accounts"
ERASE_INTERVAL_HOURS = 1


@dataclass(frozen=True)
class DigestRunResult:
    """Stable outcome of one digest run (same shape for every outcome).

    ``status`` matches the ``result`` label of ``DIGEST_JOBS_TOTAL``:
    ``skipped``, ``no_subscribers``, ``success`` or ``error``. ``failures``
    maps a stable reason code to a count, e.g. ``{"delivery_timeout": 2}``.
    """

    status: str
    total: int = 0
    sent: int = 0
    skipped: int = 0
    failed: int = 0
    failures: dict[str, int] = field(default_factory=dict)


def _delivery_failure_reason(exc: BaseException) -> str:
    """Map an exception raised while sending to a stable reason code."""
    if isinstance(exc, TimeoutError):
        return "delivery_timeout"
    if isinstance(exc, smtplib.SMTPException):
        return "delivery_provider_error"
    if isinstance(exc, SQLAlchemyError):
        return "persistence_error"
    return "delivery_error"


def _rollback_quietly(db: Session, job_id: str) -> None:
    """Roll back after a failed DB operation without masking the original error."""
    try:
        db.rollback()
    except Exception:
        log.warning("event=rollback_failed job=%s", job_id, exc_info=True)


def _finish_job(
    db: Session | None, start: float, last_run: Gauge, duration: Histogram
) -> None:
    """Record timing even for runs that never opened a session."""
    last_run.set(time.time())
    duration.observe(time.perf_counter() - start)
    if db is not None:
        db.close()


def _send_weekly_digests() -> DigestRunResult:
    """Query all active subscribers and send them their weekly digest.

    One bad subscriber never stops the run: each failure is counted under a
    stable reason code and logged with the subscriber id (never the email
    address or exception text sent to anyone). Returns a ``DigestRunResult``.
    """
    start = time.perf_counter()
    db = None
    try:
        if not settings.digest_enabled:
            log.info("event=digest_skipped reason=disabled")
            DIGEST_JOBS_TOTAL.labels(result="skipped").inc()
            return DigestRunResult(status="skipped")

        db = SessionLocal()
        subs = (
            db.query(DigestSubscription)
            .filter(DigestSubscription.is_active.is_(True))
            .all()
        )
        if not subs:
            log.info("event=digest_skipped reason=no_subscribers")
            DIGEST_JOBS_TOTAL.labels(result="no_subscribers").inc()
            return DigestRunResult(status="no_subscribers")

        total = len(subs)
        sent = 0
        skipped = 0
        failures: dict[str, int] = {}

        def record_failure(reason: str, sub_id: object) -> None:
            failures[reason] = failures.get(reason, 0) + 1
            DIGEST_EMAILS_FAILED_TOTAL.inc()
            log.warning(
                "event=digest_failed reason=%s subscriber_id=%s", reason, sub_id
            )

        for sub in subs:
            sub_id = sub.id
            email = str(sub.email or "")
            token = sub.unsubscribe_token

            # Input validation: skip malformed rows without aborting the run.
            if "@" not in email:
                skipped += 1
                log.warning(
                    "event=digest_skipped reason=invalid_email subscriber_id=%s",
                    sub_id,
                )
                continue
            if not token:
                skipped += 1
                log.warning(
                    "event=digest_skipped reason=missing_token subscriber_id=%s",
                    sub_id,
                )
                continue

            try:
                stats = compute_subscriber_stats(db, email)
            except Exception as exc:
                if isinstance(exc, SQLAlchemyError):
                    _rollback_quietly(db, JOB_ID)
                log.exception(
                    "event=digest_failed reason=stats_error subscriber_id=%s", sub_id
                )
                failures["stats_error"] = failures.get("stats_error", 0) + 1
                DIGEST_EMAILS_FAILED_TOTAL.inc()
                continue
            if not stats:
                skipped += 1
                log.debug(
                    "event=digest_skipped reason=no_stats subscriber_id=%s", sub_id
                )
                continue

            try:
                delivered = send_digest(stats, token)
            except Exception as exc:
                reason = _delivery_failure_reason(exc)
                if reason == "persistence_error":
                    _rollback_quietly(db, JOB_ID)
                log.warning(
                    "event=digest_failed reason=%s subscriber_id=%s error_type=%s",
                    reason,
                    sub_id,
                    type(exc).__name__,
                )
                failures[reason] = failures.get(reason, 0) + 1
                DIGEST_EMAILS_FAILED_TOTAL.inc()
                continue

            if not delivered:
                record_failure("delivery_failed", sub_id)
                continue

            sent += 1
            DIGEST_EMAILS_SENT_TOTAL.inc()
            sub.last_sent_at = datetime.now(UTC)
            # Commit per subscriber so one persistence failure cannot discard
            # the "already sent" record of everyone else.
            try:
                db.commit()
            except SQLAlchemyError:
                _rollback_quietly(db, JOB_ID)
                failures["persistence_error"] = failures.get("persistence_error", 0) + 1
                log.exception(
                    "event=digest_persist_failed subscriber_id=%s "
                    "note=email_sent_but_last_sent_at_not_saved",
                    sub_id,
                )

        failed = sum(failures.values())
        log.info(
            "event=digest_completed total=%d sent=%d skipped=%d failed=%d failures=%s",
            total,
            sent,
            skipped,
            failed,
            failures or "none",
        )
        DIGEST_JOBS_TOTAL.labels(result="success").inc()
        return DigestRunResult(
            status="success",
            total=total,
            sent=sent,
            skipped=skipped,
            failed=failed,
            failures=failures,
        )
    except Exception:
        DIGEST_JOBS_TOTAL.labels(result="error").inc()
        if db is None:
            raise
        _rollback_quietly(db, JOB_ID)
        log.exception("Error in weekly digest job event=digest_job_failed")
        return DigestRunResult(status="error")
    finally:
        _finish_job(db, start, DIGEST_LAST_RUN_TIMESTAMP, DIGEST_JOB_DURATION_SECONDS)


def _erase_expired_accounts() -> None:
    """Erase accounts whose data-purge retention period has ended.

    `POST /user/data-purge` only marks the account as pending deletion and
    promises erasure after the retention period; this job keeps that promise.
    """
    start = time.perf_counter()
    db = None
    try:
        db = SessionLocal()
        result = erase_expired_user_data(db)
        if result.users_erased:
            log.info(
                "Erased %d account(s) after the retention period: "
                "%d history, %d favorite and %d share record(s)",
                result.users_erased,
                result.history_deleted,
                result.favorites_deleted,
                result.shares_deleted,
            )
    except Exception:
        ERASE_JOBS_TOTAL.labels(result="error").inc()
        if db is None:
            raise
        _rollback_quietly(db, ERASE_JOB_ID)
        log.exception("Error in account erasure job event=erase_job_failed")
    else:
        ERASE_JOBS_TOTAL.labels(result="success").inc()
    finally:
        _finish_job(db, start, ERASE_LAST_RUN_TIMESTAMP, ERASE_JOB_DURATION_SECONDS)


def start_scheduler() -> None:
    """Start the background scheduler with the digest and account erasure jobs."""
    if scheduler.get_job(JOB_ID):
        return

    log.info("Starting weekly digest scheduler (cron: 0 8 * * 0)")
    scheduler.add_job(
        _send_weekly_digests,
        trigger="cron",
        day_of_week="sun",
        hour=8,
        minute=0,
        id=JOB_ID,
        replace_existing=True,
    )
    scheduler.add_job(
        _erase_expired_accounts,
        trigger="interval",
        hours=ERASE_INTERVAL_HOURS,
        id=ERASE_JOB_ID,
        replace_existing=True,
    )
    scheduler.start()


def stop_scheduler() -> None:
    """Shut down the background scheduler."""
    if scheduler.running:
        log.info("Stopping weekly digest scheduler")
        scheduler.shutdown(wait=False)
