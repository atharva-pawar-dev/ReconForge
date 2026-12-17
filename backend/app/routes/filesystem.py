"""Scoped local filesystem browser, user grant management, and native Windows file-dialog routes."""
from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from ..auth import is_loopback_client, resolve_effective_client_ip
from ..schemas import NativePickRequest
from ..services.native_picker import NativePickerUnavailableError, pick_native_path

router = APIRouter(prefix="/api/fs", tags=["filesystem"])


@router.get("/browse")
def browse_filesystem(
    request: Request,
    path: Optional[str] = Query(default=None),
) -> dict:
    ctx = request.app.state.ctx
    return ctx.fs.browse(path)


@router.get("/grants")
def list_authorized_input_locations(request: Request) -> dict:
    ctx = request.app.state.ctx
    return ctx.fs.list_grants()


@router.delete("/grants/{grant_id}")
def revoke_authorized_input_location(grant_id: str, request: Request) -> dict:
    ctx = request.app.state.ctx
    revoked = ctx.fs.revoke_grant(grant_id)
    if not revoked:
        raise KeyError(f"Authorised input location {grant_id!r} not found.")
    return {"revoked": True, "grant_id": grant_id}


@router.post("/pick")
async def pick_filesystem_native(req: NativePickRequest, request: Request):
    ctx = request.app.state.ctx
    client_ip = resolve_effective_client_ip(
        request.client.host if request.client else None,
        request.headers,
        trust_proxy_headers=ctx.settings.trust_proxy_headers,
    )
    try:
        return await asyncio.to_thread(
            pick_native_path,
            settings=ctx.settings,
            fs=ctx.fs,
            client_is_loopback=is_loopback_client(client_ip),
            kind=req.kind,
            filter_preset=req.filter_preset,
            initial_path=req.initial_path,
            title=req.title,
        )
    except NativePickerUnavailableError as exc:
        return JSONResponse(
            status_code=403,
            content={
                "error": {
                    "code": "PICKER_UNAVAILABLE",
                    "message": str(exc),
                }
            },
        )
