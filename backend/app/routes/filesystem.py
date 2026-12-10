"""Allowlisted local filesystem browser route."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query, Request

router = APIRouter(prefix="/api/fs", tags=["filesystem"])


@router.get("/browse")
def browse_filesystem(
    request: Request,
    path: Optional[str] = Query(default=None),
) -> dict:
    ctx = request.app.state.ctx
    return ctx.fs.browse(path)
