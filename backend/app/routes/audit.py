"""Operator security & operational audit log route."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query, Request

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("/events")
def list_audit_events(
    request: Request,
    limit: int = Query(default=100, ge=1, le=500),
    category: Optional[str] = Query(default=None),
) -> dict:
    ctx = request.app.state.ctx
    events = ctx.db.list_audit_events(limit=limit, category=category)
    return {"items": events, "count": len(events)}
