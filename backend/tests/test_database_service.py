from __future__ import annotations

import asyncio
import logging
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest
from app.services import database


# Use a temporary db so tests never modify the application's real db.
@pytest.fixture
def temp_db():
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()

    old_path = database.DB_PATH
    database.DB_PATH = tmp.name

    asyncio.run(database.init_db())

    yield

    database.DB_PATH = old_path


# Verify that hashing is deterministic and input-dependent.
def test_hash_code_is_deterministic():
    hash1 = database.hash_code("print('hello')")
    hash2 = database.hash_code("print('hello')")
    hash3 = database.hash_code("print('bye')")

    assert hash1 == hash2
    assert hash1 != hash3


# Verify that a saved entry can be retrieved unchanged.
def test_save_and_get_entry(temp_db):
    row_id = asyncio.run(
        database.save_entry(
            code="print('hello')",
            language="Python",
            score=95,
            issue_count=1,
        )
    )

    entry = asyncio.run(database.get_entry(row_id))

    assert entry is not None
    assert entry["language"] == "Python"
    assert entry["score"] == 95
    assert entry["issue_count"] == 1
    assert entry["code"] == "print('hello')"


# Verify that the entry count reflects successful inserts.
def test_count_entries(temp_db):
    assert asyncio.run(database.count_entries()) == 0

    asyncio.run(
        database.save_entry(
            code="print('one')",
            language="Python",
            score=100,
            issue_count=0,
        )
    )

    asyncio.run(
        database.save_entry(
            code="print('two')",
            language="Python",
            score=90,
            issue_count=1,
        )
    )

    assert asyncio.run(database.count_entries()) == 2


# Verify that deleting an entry removes it from the database.
def test_delete_entry(temp_db):
    row_id = asyncio.run(
        database.save_entry(
            code="print('hello')",
            language="Python",
            score=95,
            issue_count=1,
        )
    )

    assert asyncio.run(database.count_entries()) == 1

    deleted = asyncio.run(database.delete_entry(row_id))

    assert deleted is True
    assert asyncio.run(database.count_entries()) == 0
    assert asyncio.run(database.get_entry(row_id)) is None


# Verify that all entries can be cleared in a single operation.
def test_clear_entries(temp_db):
    asyncio.run(
        database.save_entry(
            code="print('one')",
            language="Python",
            score=100,
            issue_count=0,
        )
    )

    asyncio.run(
        database.save_entry(
            code="print('two')",
            language="Python",
            score=90,
            issue_count=1,
        )
    )

    assert asyncio.run(database.count_entries()) == 2

    deleted_count = asyncio.run(database.clear_entries())

    assert deleted_count == 2
    assert asyncio.run(database.count_entries()) == 0


# Verify that full-text search returns matching entries.
def test_search_entries(temp_db):
    asyncio.run(
        database.save_entry(
            code="print('hello world')",
            language="Python",
            score=95,
            issue_count=1,
        )
    )

    results = asyncio.run(database.search_entries("hello"))

    assert len(results) == 1

    assert results[0]["language"] == "Python"
    assert "hello world" in results[0]["code_preview"]


# Verify that entries are returned in the default descending order.
def test_get_entries_default_order(temp_db):
    asyncio.run(
        database.save_entry(
            code="print('first')",
            language="Python",
            score=80,
            issue_count=2,
        )
    )

    asyncio.run(
        database.save_entry(
            code="print('second')",
            language="Python",
            score=90,
            issue_count=1,
        )
    )

    entries = asyncio.run(database.get_entries())

    assert len(entries) == 2
    assert entries[0]["code_preview"] == "print('second')"
    assert entries[1]["code_preview"] == "print('first')"


# Verify that an invalid sort column safely falls back to the default.
def test_invalid_sort_by_fallback(temp_db):
    asyncio.run(
        database.save_entry(
            code="print('hello')",
            language="Python",
            score=95,
            issue_count=1,
        )
    )

    entries = asyncio.run(database.get_entries(sort_by="definitely_not_a_column"))

    assert len(entries) == 1
    assert entries[0]["language"] == "Python"


# Verify that an invalid sort order safely falls back to the default.
def test_invalid_order_fallback(temp_db):
    asyncio.run(
        database.save_entry(
            code="print('hello')",
            language="Python",
            score=95,
            issue_count=1,
        )
    )

    entries = asyncio.run(database.get_entries(order="banana"))

    assert len(entries) == 1
    assert entries[0]["language"] == "Python"


# Verify init_db can run twice (idempotent migrations / duplicate columns).
def test_init_db_is_idempotent(temp_db):
    asyncio.run(database.init_db())
    asyncio.run(database.init_db())

    assert asyncio.run(database.count_entries()) == 0


# Invalid FTS MATCH syntax should soft-fail to an empty list, not raise.
def test_search_invalid_fts_query_returns_empty(temp_db):
    asyncio.run(
        database.save_entry(
            code="print('hello world')",
            language="Python",
            score=95,
            issue_count=1,
        )
    )

    results = asyncio.run(database.search_entries('"""'))
    assert results == []

    results_and = asyncio.run(database.search_entries("AND"))
    assert results_and == []


# Deleting a missing id returns False without raising.
def test_delete_missing_entry_returns_false(temp_db):
    deleted = asyncio.run(database.delete_entry(999_999))
    assert deleted is False


# Connection / operational failures are logged and re-raised.
def test_save_entry_raises_on_connection_failure(temp_db, caplog):
    with patch(
        "app.services.database.aiosqlite.connect",
        side_effect=OSError("connection refused"),
    ):
        with caplog.at_level(logging.ERROR, logger="ai_assistant.api"):
            with pytest.raises(OSError, match="connection refused"):
                asyncio.run(
                    database.save_entry(
                        code="print('fail')",
                        language="Python",
                        score=1,
                        issue_count=0,
                    )
                )

    assert any("save_entry" in record.message for record in caplog.records)


def test_init_db_preserves_legacy_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Upgrade a populated database from before full code and results were stored."""
    path = tmp_path / "legacy.db"
    monkeypatch.setattr(database, "DB_PATH", str(path))
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            """
            CREATE TABLE history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code_hash TEXT NOT NULL,
                language TEXT NOT NULL,
                score INTEGER,
                issue_count INTEGER,
                timestamp TEXT NOT NULL DEFAULT (datetime('now')),
                code_preview TEXT NOT NULL
            );
            INSERT INTO history (id, code_hash, language, code_preview)
            VALUES (42, 'old-hash', 'Python', 'legacy preview');
            """
        )

    asyncio.run(database.init_db())
    legacy = asyncio.run(database.get_entry(42))
    assert legacy is not None
    assert legacy["code_preview"] == "legacy preview"
    assert legacy["code"] is None
    assert legacy["result_json"] is None

    row_id = asyncio.run(
        database.save_entry("x = 1", "Python", 100, 0, result_json="{}")
    )
    saved = asyncio.run(database.get_entry(row_id))
    assert saved is not None
    assert saved["code"] == "x = 1"
    assert saved["result_json"] == "{}"


def test_save_entry_rolls_back_when_index_write_fails(temp_db: None) -> None:
    """A failed second insert must leave previously committed history intact."""
    original = asyncio.run(database.save_entry("original", "Python", 90, 1))
    with closing(sqlite3.connect(database.DB_PATH)) as db:
        db.execute("DROP TABLE fts_history")

    with pytest.raises(sqlite3.OperationalError, match="fts_history"):
        asyncio.run(database.save_entry("retry", "Python", 100, 0))

    assert asyncio.run(database.count_entries()) == 1
    assert asyncio.run(database.get_entry(original)) is not None

    asyncio.run(database.init_db())
    retry = asyncio.run(database.save_entry("retry", "Python", 100, 0))
    assert asyncio.run(database.count_entries()) == 2
    assert [row["id"] for row in asyncio.run(database.search_entries("retry"))] == [
        retry
    ]


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("%", ["rate = '50%'"]),
        ("_", ["my_var = 1"]),
        ("y_v", ["my_var = 1"]),
        ("m%r", []),
        ("\\", [r"path = 'a\b'"]),
        ("MY_VAR", ["my_var = 1"]),
    ],
)
def test_search_entries_treats_like_wildcards_as_text(temp_db, query, expected):
    asyncio.run(database.init_db())
    for code in ("x = 100", "rate = '50%'", "my_var = 1", r"path = 'a\b'"):
        asyncio.run(database.save_entry(code, "python", 80, 0))

    results = asyncio.run(database.search_entries(query))

    assert [row["code_preview"] for row in results] == expected
