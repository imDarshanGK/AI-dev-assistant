"""Weekly digest email — SMTP sending and HTML template."""

from __future__ import annotations

import json
import logging
import secrets
import smtplib
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape
from typing import cast
from urllib.parse import urlencode

from sqlalchemy.orm import Session

from ..config import settings
from ..models import QueryHistory, User
from ..observability import (
    EMAIL_SEND_DURATION_SECONDS,
    EMAIL_SENT_TOTAL,
    metrics_enabled,
)

logger = logging.getLogger(__name__)
log = logger

# ── Helpers ──────────────────────────────────────────────────────────────────


def _generate_token() -> str:
    return secrets.token_urlsafe(32)


def _build_unsubscribe_url(email: str, token: str) -> str:
    """Build the one-click unsubscribe URL for digest emails."""
    base = settings.digest_base_url.rstrip("/")
    query = urlencode({"email": email, "token": token})
    return f"{base}/subscribe/unsubscribe?{query}"


def _app_url() -> str:
    """Link to the web app of this deployment, from `DIGEST_BASE_URL`.

    Nothing ever set a per-stats `base_url`, so the old fallback sent
    self-hosted deployments to the public demo.
    """
    return f"{settings.digest_base_url.rstrip('/')}/app"


def _load_result(result_json: str | None) -> dict:
    """Parse a stored analysis result.

    `POST /user/history` accepts any valid JSON, so a record may hold a list, a
    string or `null`. Anything that is not a JSON object counts as empty.
    """
    try:
        data = json.loads(result_json or "")
    except (ValueError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _section(data: dict, key: str) -> dict:
    """Return one part of a result (`explanation`, `debugging`, `suggestions`).

    A full analysis nests each part under its own key. A record saved from a
    single endpoint is that part itself, and a single-mode run stores `null`
    for the parts it did not produce, so the record is used as a fallback.
    """
    value = data.get(key)
    return value if isinstance(value, dict) else data


def _result_language(data: dict) -> str | None:
    language = _section(data, "explanation").get("language") or data.get("language")
    return language if isinstance(language, str) and language.strip() else None


def _result_score(data: dict) -> int | None:
    score = _section(data, "suggestions").get("overall_score")
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return None
    return int(score)


def _result_issues(data: dict) -> list[dict]:
    issues = _section(data, "debugging").get("issues")
    if not isinstance(issues, list):
        return []
    return [issue for issue in issues if isinstance(issue, dict)]


def _parse_score(result_json: str) -> int | None:
    """Extract overall_score from an analysis result JSON."""
    return _result_score(_load_result(result_json))


def _average_score(scores: list[int]) -> float | None:
    """Return the rounded mean score, or None when the list is empty."""
    return round(sum(scores) / len(scores), 1) if scores else None


def _average_score(scores: list[int]) -> float | None:
    """Return the rounded mean score, or None when the list is empty."""
    return round(sum(scores) / len(scores), 1) if scores else None


def _most_common_bug(issues: list[dict]) -> str | None:
    """Return the most frequent bug type from a list of debug issues."""
    types = [
        issue["type"]
        for issue in issues
        if isinstance(issue.get("type"), str) and issue["type"]
    ]
    if not types:
        return None
    return Counter(types).most_common(1)[0][0]


# ── Stats computation ─────────────────────────────────────────────────────────


def compute_subscriber_stats(db: Session, email: str) -> dict | None:
    """Compute weekly analysis stats for a subscriber.

    Returns a dict ready for the email template, or None if the user
    has no analysis history.
    """
    user = db.query(User).filter(User.email == email).first()
    if not user:
        return None

    now = datetime.now(UTC)
    week_ago = now - timedelta(days=7)
    two_weeks_ago = now - timedelta(days=14)

    this_week: list[QueryHistory] = (
        db.query(QueryHistory)
        .filter(
            QueryHistory.user_id == user.id,
            QueryHistory.created_at >= week_ago,
        )
        .all()
    )

    if not this_week:
        return None

    last_week: list[QueryHistory] = (
        db.query(QueryHistory)
        .filter(
            QueryHistory.user_id == user.id,
            QueryHistory.created_at >= two_weeks_ago,
            QueryHistory.created_at < week_ago,
        )
        .all()
    )

    total = len(this_week)
    languages: set[str] = set()
    scores: list[int] = []
    all_issues: list[dict] = []

    skipped_rows = 0
    for h in this_week:
        # Stored results may have any shape; the helpers above read only
        # the types they need, so one odd record cannot end the digest.
        data = _load_result(cast(str, h.result_json))
        if not data:
            skipped_rows += 1
            continue

        lang = _result_language(data)
        if lang:
            languages.add(lang)
        parsed_score = _result_score(data)
        if parsed_score is not None:
            scores.append(parsed_score)
        all_issues.extend(_result_issues(data))

    if skipped_rows:
        log.warning(
            "event=digest_stats_rows_skipped reason=malformed_result_json "
            "user_id=%s skipped=%d of=%d",
            user.id,
            skipped_rows,
            total,
        )

    avg_score = _average_score(scores)

    last_scores = [
        s
        for h in last_week
        if (s := _parse_score(cast(str, h.result_json))) is not None
    ]
    prev_avg = _average_score(last_scores)

    improvement: float | None = None
    trend: str = "stable"

    if avg_score is not None and prev_avg is not None and prev_avg > 0:
        improvement = round(((avg_score - prev_avg) / prev_avg) * 100, 1)
        if improvement > 2:
            trend = "up"
        elif improvement < -2:
            trend = "down"

    top_bug = _most_common_bug(all_issues)

    return {
        "email": email,
        "total_analyses": total,
        "languages": sorted(languages) if languages else ["Unknown"],
        "avg_score": avg_score,
        "prev_avg": prev_avg,
        "improvement": improvement,
        "trend": trend,
        "top_bug": top_bug,
        "total_issues": len(all_issues),
        "week_start": week_ago.strftime("%b %d"),
        "week_end": now.strftime("%b %d, %Y"),
    }


# ── Email template ────────────────────────────────────────────────────────────


def _build_html(stats: dict, unsubscribe_url: str) -> str:
    """Render the weekly digest HTML email."""
    score_line = ""
    if stats["avg_score"] is not None:
        emoji = {"up": "📈", "down": "📉", "stable": "➡️"}.get(stats["trend"], "➡️")
        arrow = {"up": "↑", "down": "↓", "stable": "→"}.get(stats["trend"], "→")
        change = ""
        if stats["improvement"] is not None:
            change = f" ({arrow} {abs(stats['improvement'])}% vs last week)"

        score_line = f"""
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;"><strong>Average Score</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;text-align:right;">{stats["avg_score"]}/100 {emoji}{change}</td>
        </tr>"""

    bug_line = ""
    if stats["top_bug"]:
        bug_line = f"""
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;"><strong>Most Common Bug</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;text-align:right;">{escape(stats["top_bug"])}</td>
        </tr>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;padding:0;background:#f4f1ec;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0">
<tr><td align="center" style="padding:32px 16px;">
  <table role="presentation" width="560" cellpadding="0" cellspacing="0" style="background:#ffffff;border-radius:8px;overflow:hidden;box-shadow:0 1px 3px rgba(0,0,0,0.08);">
    <tr><td style="background:#1a1a2e;padding:24px 32px;text-align:center;">
      <h1 style="margin:0;color:#f0a030;font-size:1.4rem;">QyverixAI Weekly Digest</h1>
      <p style="margin:4px 0 0;color:#aaa;font-size:0.85rem;">{escape(stats["week_start"])} – {escape(stats["week_end"])}</p>
    </td></tr>
    <tr><td style="padding:24px 32px;">
      <p style="margin:0 0 16px;color:#333;font-size:0.95rem;">Here&#39;s your weekly code analysis summary.</p>
      <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border:1px solid #e0dcd4;border-radius:6px;">
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;"><strong>Analyses Run</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;text-align:right;">{stats["total_analyses"]}</td>
        </tr>
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;"><strong>Languages</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;text-align:right;">{escape(", ".join(stats["languages"]))}</td>
        </tr>
        {score_line}
        <tr>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;"><strong>Issues Found</strong></td>
          <td style="padding:8px 12px;border-bottom:1px solid #e0dcd4;text-align:right;">{stats["total_issues"]}</td>
        </tr>
        {bug_line}
      </table>
    </td></tr>
    <tr><td style="padding:0 32px 24px;text-align:center;">
      <a href="{escape(_app_url())}" style="display:inline-block;padding:10px 24px;background:#f0a030;color:#1a1a2e;text-decoration:none;border-radius:6px;font-weight:bold;font-size:0.9rem;">Open QyverixAI</a>
    </td></tr>
    <tr><td style="padding:16px 32px;background:#faf8f5;font-size:0.75rem;color:#888;text-align:center;">
      <p style="margin:0;">This email was sent to {escape(stats["email"])} because you subscribed to the QyverixAI weekly digest.</p>
      <p style="margin:4px 0 0;"><a href="{escape(unsubscribe_url)}" style="color:#888;text-decoration:underline;">Unsubscribe</a></p>
    </td></tr>
  </table>
</td></tr></table>
</body>
</html>"""


def _build_text(stats: dict, unsubscribe_url: str) -> str:
    """Plain-text fallback for the digest email."""
    score = (
        f"Average Score: {stats['avg_score']}/100"
        if stats["avg_score"] is not None
        else ""
    )
    bug = f"Most Common Bug: {stats['top_bug']}" if stats["top_bug"] else ""

    return (
        f"QyverixAI Weekly Digest\n"
        f"{stats['week_start']} \u2013 {stats['week_end']}\n\n"
        f"Analyses Run: {stats['total_analyses']}\n"
        f"Languages: {', '.join(stats['languages'])}\n"
        f"{score}\n"
        f"Issues Found: {stats['total_issues']}\n"
        f"{bug}\n\n"
        f"Open QyverixAI: {_app_url()}\n\n"
        f"Unsubscribe: {unsubscribe_url}"
    )


def _build_digest_message(stats: dict, unsubscribe_url: str) -> MIMEMultipart:
    """Construct the multipart plain-text + HTML digest email message."""
    recipient = stats["email"]
    msg = MIMEMultipart("alternative")
    msg["Subject"] = (
        f"QyverixAI Weekly Digest — {stats['week_start']} to {stats['week_end']}"
    )
    msg["From"] = settings.email_from
    msg["To"] = recipient
    msg.attach(MIMEText(_build_text(stats, unsubscribe_url), "plain"))
    msg.attach(MIMEText(_build_html(stats, unsubscribe_url), "html"))
    return msg


# ── SMTP send ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class DigestSendResult:
    """Stable outcome of sending one digest (same shape for every outcome).

    ``reason`` is ``None`` on success, otherwise one of the codes in
    ``SEND_FAILURE_REASONS``. It never contains addresses or error text.
    """

    ok: bool
    reason: str | None = None
    retryable: bool = False


SEND_FAILURE_REASONS: dict[str, bool] = {
    "not_configured": False,
    "invalid_stats": False,
    "timeout": True,
    "connection_error": True,
    "auth_error": False,
    "recipient_rejected": False,
    "provider_error": True,
    "unexpected_error": False,
}


def _classify_send_failure(exc: BaseException) -> str:
    """Map an exception raised while building or sending to a stable reason.

    Order matters: ``smtplib.SMTPException`` and ``TimeoutError`` both
    subclass ``OSError``, so the specific types are checked first.
    """
    if isinstance(exc, (KeyError, TypeError, ValueError)):
        return "invalid_stats"
    if isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return "auth_error"
    if isinstance(exc, (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused)):
        return "recipient_rejected"
    if isinstance(exc, (smtplib.SMTPConnectError, smtplib.SMTPServerDisconnected)):
        return "connection_error"
    if isinstance(exc, smtplib.SMTPException):
        return "provider_error"
    if isinstance(exc, OSError):
        return "connection_error"
    return "unexpected_error"


def _record_send_metrics(start_time: float, status: str) -> None:
    if metrics_enabled():
        duration = time.perf_counter() - start_time
        EMAIL_SEND_DURATION_SECONDS.labels(type="digest").observe(duration)
        EMAIL_SENT_TOTAL.labels(type="digest", status=status).inc()


def send_digest_result(stats: dict, unsubscribe_token: str) -> DigestSendResult:
    """Build and send a weekly digest email via SMTP; never raises.

    Failures are returned as a ``DigestSendResult`` with a stable reason code.
    The log line carries the reason and exception type only: SMTP error text
    can echo recipient addresses and server banners, so it is not logged.
    """
    if not settings.digest_enabled or not settings.smtp_host:
        log.warning(
            "event=digest_send_failed reason=not_configured "
            "digest_enabled=%s smtp_host_set=%s",
            bool(settings.digest_enabled),
            bool(settings.smtp_host),
        )
        return DigestSendResult(ok=False, reason="not_configured", retryable=False)

    start_time = time.perf_counter()

    try:
        unsubscribe_url = _build_unsubscribe_url(stats["email"], unsubscribe_token)
        msg = _build_digest_message(stats, unsubscribe_url)

        # Port 465 expects TLS from the first byte; a plain connection to it
        # hangs until the timeout.
        connect = smtplib.SMTP_SSL if settings.smtp_port == 465 else smtplib.SMTP
        with connect(
            settings.smtp_host,
            settings.smtp_port,
            timeout=30,
        ) as server:
            if settings.smtp_port == 587:
                server.starttls()
            if settings.smtp_user:
                server.login(settings.smtp_user, settings.smtp_pass)
            server.send_message(msg)

        _record_send_metrics(start_time, "success")

        log.info(
            "event=digest_send_succeeded",
            extra={
                "email_type": "digest",
                "status": "success",
                "duration_ms": round(
                    (time.perf_counter() - start_time) * 1000,
                    2,
                ),
            },
        )

    except Exception as exc:
        reason = _classify_send_failure(exc)
        retryable = SEND_FAILURE_REASONS[reason]

        _record_send_metrics(start_time, "failed")

        log.warning(
            "event=digest_send_failed reason=%s retryable=%s error_type=%s",
            reason,
            retryable,
            type(exc).__name__,
            extra={
                "email_type": "digest",
                "status": "failed",
                "failure_type": type(exc).__name__,
            },
        )

        return DigestSendResult(
            ok=False,
            reason=reason,
            retryable=retryable,
        )

    return DigestSendResult(ok=True)


def send_digest(stats: dict, unsubscribe_token: str) -> bool:
    """Send a weekly digest email. Returns True on success, False on failure.

    Thin wrapper over ``send_digest_result`` kept for existing callers; use
    that function when the failure reason matters.
    """
    return send_digest_result(stats, unsubscribe_token).ok
