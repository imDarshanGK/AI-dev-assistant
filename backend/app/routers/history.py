"""
History router — save, retrieve, search and delete analysis history entries.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Awaitable
from typing import Annotated, TypeVar

from fastapi import APIRouter, HTTPException, Path, Query
from pydantic import AfterValidator, BaseModel, Field

from ..services import database

logger = logging.getLogger(__name__)

router = APIRouter()

_T = TypeVar("_T")


async def _run_history_op(operation: str, awaitable: Awaitable[_T]) -> _T:
    """Execute a history database operation, mapping storage errors to HTTP 503."""
    try:
        return await awaitable
    except (sqlite3.Error, OSError) as exc:
        logger.error(
            "history_db_operation_failed operation=%s error_type=%s",
            operation,
            type(exc).__name__,
            exc_info=True,
        )
        raise HTTPException(
            status_code=503,
            detail="History database is temporarily unavailable.",
        ) from exc


SQLITE_MAX_INTEGER = 2**63 - 1
HistoryEntryId = Annotated[int, Path(gt=0, le=SQLITE_MAX_INTEGER)]


def _require_utf8(value: str) -> str:
    """Reject text SQLite cannot store, such as an unpaired surrogate."""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError("must be valid Unicode text") from None
    return value


Utf8Text = Annotated[str, AfterValidator(_require_utf8)]


class HistorySaveRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=50000, pattern=r"\S")
    language: str = Field(..., pattern=r"\S")
    score: int | None = Field(None, ge=0, le=100)
    issue_count: int | None = Field(None, ge=0, le=SQLITE_MAX_INTEGER)
    result_json: Utf8Text | None = None


class HistoryEntry(BaseModel):
    id: int
    code_hash: str
    language: str
    score: int | None
    issue_count: int | None
    timestamp: str
    code_preview: str


class HistoryDetailResponse(BaseModel):
    id: int
    code_hash: str
    language: str
    score: int | None
    issue_count: int | None
    timestamp: str
    code_preview: str
    code: str | None
    result_json: str | None


class PaginationMeta(BaseModel):
    total: int
    limit: int
    offset: int
    sort_by: str
    order: str


class HistoryResponse(BaseModel):
    items: list[HistoryEntry]
    meta: PaginationMeta


@router.post("/", response_model=dict, status_code=201)
async def save_history(body: HistorySaveRequest):
    entry_id = await _run_history_op(
        "save_entry",
        database.save_entry(
            code=body.code,
            language=body.language,
            score=body.score,
            issue_count=body.issue_count,
            result_json=body.result_json,
        ),
    )
    return {"id": entry_id, "status": "saved"}


@router.get("/search", response_model=list[HistoryEntry])
async def search_history(
    q: str = Query(..., min_length=1, max_length=200),
    limit: int = Query(20, ge=1, le=100),
):
    return await _run_history_op(
        "search_entries", database.search_entries(q=q, limit=limit)
    )


@router.get("/", response_model=HistoryResponse)
async def get_history(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=SQLITE_MAX_INTEGER),
    sort_by: str = Query("timestamp", pattern="^(timestamp|score|issue_count|id)$"),
    order: str = Query("desc", pattern="^(asc|desc)$"),
):
    total = await _run_history_op("count_entries", database.count_entries())
    items = await _run_history_op(
        "get_entries",
        database.get_entries(limit=limit, offset=offset, sort_by=sort_by, order=order),
    )
    return {
        "items": items,
        "meta": {
            "total": total,
            "limit": limit,
            "offset": offset,
            "sort_by": sort_by,
            "order": order,
        },
    }


@router.get("/{entry_id}", response_model=HistoryDetailResponse)
async def get_history_entry(entry_id: HistoryEntryId):
    entry = await _run_history_op("get_entry", database.get_entry(entry_id))
    if not entry:
        raise HTTPException(status_code=404, detail="History entry not found.")
    return entry


@router.delete("/", response_model=dict)
async def clear_history():
    await _run_history_op("clear_entries", database.clear_entries())
    return {"status": "cleared"}


@router.delete("/{entry_id}", response_model=dict)
async def delete_history(entry_id: HistoryEntryId):
    deleted = await _run_history_op("delete_entry", database.delete_entry(entry_id))
    if not deleted:
        raise HTTPException(status_code=404, detail="History entry not found.")
    return {"id": entry_id, "status": "deleted"}
