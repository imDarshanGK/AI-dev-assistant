"""
SQLite database service using aiosqlite for persistent history storage.
Full-text search is powered by SQLite FTS5.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import sqlite3
import time

import aiosqlite

from ..observability import (
    DB_OPERATION_DURATION_SECONDS,
    DB_OPERATIONS_TOTAL,
    metrics_enabled,
)

logger = logging.getLogger("ai_assistant.api")


DB_PATH = os.getenv("HISTORY_DB_PATH", "history.db")

_SUMMARY_COLUMNS = (
    "id, code_hash, language, score, issue_count, timestamp, code_preview"
)


async def _ensure_history_db_ready() -> None:
    """Initialize the history database only when the schema is missing or the file is new."""
    if not os.path.exists(DB_PATH):
        await init_db()
        return

    try:
        with sqlite3.connect(DB_PATH) as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='history'"
            ).fetchone()
        if row is None:
            await init_db()
    except (sqlite3.Error, OSError) as exc:
        # Let the actual DB operation surface the connection issue; avoid
        # triggering an unrelated init_db failure during a preflight check.
        logger.warning("db_preflight_failed detail=%s", exc)
        return


@contextlib.contextmanager
def record_db_metric(operation: str):
    if not metrics_enabled():
        yield
        return

    start_time = time.perf_counter()
    status = "success"
    try:
        yield
    except Exception:
        status = "failed"
        raise
    finally:
        duration = time.perf_counter() - start_time
        DB_OPERATION_DURATION_SECONDS.labels(operation=operation).observe(duration)
        DB_OPERATIONS_TOTAL.labels(operation=operation, status=status).inc()


def _log_db_failure(operation: str, exc: BaseException) -> None:
    """Log a database failure with operation context before re-raising."""
    logger.error(
        "db_operation_failed operation=%s detail=%s",
        operation,
        str(exc),
        exc_info=True,
    )


@contextlib.asynccontextmanager
async def _db_operation(
    operation: str,
    *,
    ensure_ready: bool = True,
    row_factory: bool = False,
):
    """Run an async SQLite operation with readiness check, metrics, and error logging."""
    if ensure_ready:
        await _ensure_history_db_ready()
    with record_db_metric(operation):
        try:
            async with aiosqlite.connect(DB_PATH) as db:
                if row_factory:
                    db.row_factory = aiosqlite.Row
                yield db
        except Exception as exc:
            _log_db_failure(operation, exc)
            raise


async def _fetch_dicts(cursor: aiosqlite.Cursor) -> list[dict]:
    """Fetch all rows from a cursor as a list of dictionaries."""
    rows = await cursor.fetchall()
    return [dict(row) for row in rows]


def _is_duplicate_column_error(exc: BaseException) -> bool:
    """Return True when SQLite reports that an ALTER ADD COLUMN is redundant."""
    message = str(exc).lower()
    return "duplicate column" in message


async def _safe_add_column(db: aiosqlite.Connection, ddl: str) -> None:
    """Run an ALTER TABLE ADD COLUMN, ignoring only duplicate-column errors."""
    try:
        await db.execute(ddl)
    except Exception as exc:
        if _is_duplicate_column_error(exc):
            logger.debug("db_migration_skip detail=%s", str(exc))
            return
        _log_db_failure("init_db_migration", exc)
        raise


async def init_db() -> None:
    async with _db_operation("init_db", ensure_ready=False) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS history (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                code_hash   TEXT NOT NULL,
                language    TEXT NOT NULL,
                score       INTEGER,
                issue_count INTEGER,
                timestamp   TEXT NOT NULL DEFAULT (datetime('now')),
                code_preview TEXT NOT NULL,
                code        TEXT,
                result_json TEXT
            )
        """)
        await _safe_add_column(db, "ALTER TABLE history ADD COLUMN code TEXT")
        await _safe_add_column(db, "ALTER TABLE history ADD COLUMN result_json TEXT")
        await db.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS fts_history
            USING fts5(code_preview, content=history, content_rowid=id)
        """)
        await db.execute(
            "CREATE INDEX IF NOT EXISTS idx_timestamp ON history(timestamp DESC)"
        )
        await db.commit()


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def save_entry(
    code: str,
    language: str,
    score: int | None,
    issue_count: int | None,
    result_json: str | None = None,
) -> int:
    async with _db_operation("save_entry") as db:
        code_hash = hash_code(code)
        preview = code.strip()[:120].replace("\n", " ")
        cursor = await db.execute(
            """
            INSERT INTO history (code_hash, language, score, issue_count, code_preview, code, result_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code_hash,
                language,
                score,
                issue_count,
                preview,
                code,
                result_json,
            ),
        )
        row_id = cursor.lastrowid
        await db.execute(
            "INSERT INTO fts_history(rowid, code_preview) VALUES (?, ?)",
            (row_id, preview),
        )
        await db.commit()
        return row_id


async def count_entries() -> int:
    async with _db_operation("count_entries") as db:
        cursor = await db.execute("SELECT COUNT(*) FROM history")
        row = await cursor.fetchone()
        return row[0] if row else 0


async def get_entries(
    limit: int = 20, offset: int = 0, sort_by: str = "timestamp", order: str = "desc"
) -> list[dict]:
    async with _db_operation("get_entries", row_factory=True) as db:
        allowed_sort_columns = {"timestamp", "score", "issue_count", "id"}
        allowed_orders = {"asc", "desc"}
        if sort_by not in allowed_sort_columns:
            sort_by = "timestamp"
        if order.lower() not in allowed_orders:
            order = "desc"
        query = f"""
            SELECT {_SUMMARY_COLUMNS}
            FROM history
            ORDER BY {sort_by} {order}, id DESC
            LIMIT ? OFFSET ?
        """
        cursor = await db.execute(query, (limit, offset))
        return await _fetch_dicts(cursor)


def _escape_like(text: str) -> str:
    """Escape LIKE wildcards so user input matches literally (ESCAPE '\\')."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def search_entries(q: str, limit: int = 20) -> list[dict]:
    await _ensure_history_db_ready()
    with record_db_metric("search_entries"):
        q = q[:200].strip()

        if not q:
            return []

        try:
            async with aiosqlite.connect(DB_PATH) as db:
                db.row_factory = aiosqlite.Row
                search_term = f"%{_escape_like(q)}%"
                cursor = await db.execute(
                    rf"""
                    SELECT {_SUMMARY_COLUMNS}
                    FROM history
                    WHERE code_preview LIKE ? ESCAPE '\' COLLATE NOCASE
                       OR code LIKE ? ESCAPE '\' COLLATE NOCASE
                       OR language LIKE ? ESCAPE '\' COLLATE NOCASE
                       OR timestamp LIKE ? ESCAPE '\' COLLATE NOCASE
                    ORDER BY timestamp DESC
                    LIMIT ?
                    """,
                    (
                        search_term,
                        search_term,
                        search_term,
                        search_term,
                        limit,
                    ),
                )
                return await _fetch_dicts(cursor)
        except Exception as exc:
            _log_db_failure("search_entries", exc)
            raise


async def delete_entry(entry_id: int) -> bool:
    async with _db_operation("delete_entry") as db:
        cursor = await db.execute("DELETE FROM history WHERE id = ?", (entry_id,))
        await db.execute("DELETE FROM fts_history WHERE rowid = ?", (entry_id,))
        await db.commit()
        return cursor.rowcount > 0


async def get_entry(entry_id: int) -> dict | None:
    async with _db_operation("get_entry", row_factory=True) as db:
        cursor = await db.execute(
            f"""
            SELECT {_SUMMARY_COLUMNS}, code, result_json
            FROM history
            WHERE id = ?
            """,
            (entry_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None


async def clear_entries() -> int:
    async with _db_operation("clear_entries") as db:
        cursor = await db.execute("DELETE FROM history")
        await db.execute("DELETE FROM fts_history")
        await db.commit()
        return cursor.rowcount
