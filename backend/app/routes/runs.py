"""Run lifecycle, history, UAT run comparison, cancellation, and allowlisted artifact download routes."""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, JSONResponse

from ..auth import resolve_effective_client_ip
from ..schemas import CreateRunRequest

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.post("", status_code=202)
async def create_run(req: CreateRunRequest, request: Request):
    ctx = request.app.state.ctx
    record = await asyncio.to_thread(ctx.runs.create_and_enqueue_run, req)
    principal = getattr(request.state, "principal", None)
    client_ip = resolve_effective_client_ip(
        request.client.host if request.client else None,
        request.headers,
        trust_proxy_headers=ctx.settings.trust_proxy_headers,
    )
    ctx.db.record_audit_event(
        category="run",
        action="RUN_CREATED",
        outcome="SUCCESS",
        actor_role=principal.role if principal else "operator",
        client_ip=client_ip,
        request_id=getattr(request.state, "request_id", None),
        resource_id=record["run_id"],
        detail={"mode": req.mode, "total_pairs": record.get("total_pairs")},
    )
    return JSONResponse(
        status_code=202,
        content={
            "run_id": record["run_id"],
            "status": record["status"],
            "run": record,
        },
    )


@router.get("")
def list_runs(
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    status: Optional[str] = Query(default=None),
    outcome: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
) -> dict:
    ctx = request.app.state.ctx
    total, items = ctx.db.list_runs(
        limit=limit,
        offset=offset,
        status=status,
        outcome=outcome,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
    )
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/compare")
async def compare_runs(
    request: Request,
    baseline_run_id: str = Query(..., min_length=1),
    candidate_run_id: str = Query(..., min_length=1),
) -> dict:
    ctx = request.app.state.ctx
    return await asyncio.to_thread(ctx.runs.compare_runs, baseline_run_id, candidate_run_id)


@router.get("/{run_id}")
def get_run(run_id: str, request: Request) -> dict:
    ctx = request.app.state.ctx
    rec = ctx.db.get_run(run_id, include_details=True)
    if not rec:
        raise KeyError(f"Run {run_id!r} not found.")
    return rec


@router.get("/{run_id}/events")
def get_run_events(
    run_id: str,
    request: Request,
    after_seq: int = Query(default=0, ge=0),
) -> dict:
    ctx = request.app.state.ctx
    rec = ctx.db.get_run(run_id, include_details=False)
    if not rec:
        raise KeyError(f"Run {run_id!r} not found.")
    events = ctx.db.list_run_events(run_id, after_seq=after_seq)
    return {"run_id": run_id, "status": rec["status"], "events": events}


@router.post("/{run_id}/cancel")
def cancel_run(run_id: str, request: Request) -> dict:
    ctx = request.app.state.ctx
    updated = ctx.runs.cancel_run(run_id)
    principal = getattr(request.state, "principal", None)
    client_ip = resolve_effective_client_ip(
        request.client.host if request.client else None,
        request.headers,
        trust_proxy_headers=ctx.settings.trust_proxy_headers,
    )
    ctx.db.record_audit_event(
        category="run",
        action="RUN_CANCELLED",
        outcome="SUCCESS",
        actor_role=principal.role if principal else "operator",
        client_ip=client_ip,
        request_id=getattr(request.state, "request_id", None),
        resource_id=run_id,
    )
    return {"run_id": run_id, "status": updated["status"], "run": updated}


@router.get("/{run_id}/artifacts")
def list_run_artifacts(run_id: str, request: Request) -> dict:
    ctx = request.app.state.ctx
    items = ctx.artifacts.list_artifacts(run_id)
    return {"run_id": run_id, "artifacts": items}


@router.get("/{run_id}/artifacts/{artifact_id}")
def download_run_artifact(run_id: str, artifact_id: str, request: Request):
    ctx = request.app.state.ctx
    file_path, file_name, media_type = ctx.artifacts.resolve_download(run_id, artifact_id)
    return FileResponse(
        path=str(file_path),
        filename=file_name,
        media_type=media_type,
    )
