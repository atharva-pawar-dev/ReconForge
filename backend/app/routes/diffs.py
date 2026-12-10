"""Server-side cursor-paginated diff explorer route."""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Path, Query, Request

router = APIRouter(prefix="/api/runs", tags=["diffs"])


@router.get("/{run_id}/pairs/{pair_index}/diffs")
async def get_pair_diffs(
    request: Request,
    run_id: str = Path(..., min_length=1),
    pair_index: int = Path(..., ge=1),
    cursor: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    status: Optional[str] = Query(default=None),
    column: Optional[str] = Query(default=None),
    pk_search: Optional[str] = Query(default=None),
    failing_columns_only: bool = Query(default=False),
) -> dict:
    ctx = request.app.state.ctx
    return await asyncio.to_thread(
        ctx.runs.query_diffs,
        run_id,
        pair_index,
        cursor=cursor,
        limit=limit,
        status=status,
        column=column,
        pk_search=pk_search,
        failing_columns_only=failing_columns_only,
    )
