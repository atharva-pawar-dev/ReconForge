"""Dataset, folder-batch, shard, and manifest inspection route."""
from __future__ import annotations

import asyncio
from fastapi import APIRouter, Request

from ..schemas import InspectRequest

router = APIRouter(prefix="/api", tags=["inspect"])


@router.post("/inspect")
async def post_inspect(req: InspectRequest, request: Request) -> dict:
    ctx = request.app.state.ctx
    # Run DuckDB/file inspection in worker thread pool off the async event loop
    return await asyncio.to_thread(ctx.inspect.inspect, req)
