"""Saved profile CRUD and portable `.recon.json` import/export routes."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..schemas import ProfileCreateRequest, ProfileImportRequest, ProfileUpdateRequest

router = APIRouter(prefix="/api/profiles", tags=["profiles"])


@router.get("")
def list_profiles(request: Request) -> dict:
    ctx = request.app.state.ctx
    return {"items": ctx.profiles.list_profiles()}


@router.post("", status_code=201)
def create_profile(req: ProfileCreateRequest, request: Request) -> dict:
    ctx = request.app.state.ctx
    return ctx.profiles.create_profile(req)


@router.post("/import", status_code=201)
def import_profile(req: ProfileImportRequest, request: Request) -> dict:
    ctx = request.app.state.ctx
    return ctx.profiles.import_profile(req)


@router.get("/{profile_id}")
def get_profile(profile_id: str, request: Request) -> dict:
    ctx = request.app.state.ctx
    return ctx.profiles.get_profile(profile_id)


@router.put("/{profile_id}")
def update_profile(profile_id: str, req: ProfileUpdateRequest, request: Request) -> dict:
    ctx = request.app.state.ctx
    return ctx.profiles.update_profile(profile_id, req)


@router.delete("/{profile_id}")
def delete_profile(profile_id: str, request: Request) -> dict:
    ctx = request.app.state.ctx
    ctx.profiles.delete_profile(profile_id)
    return {"deleted": True, "profile_id": profile_id}


@router.get("/{profile_id}/export")
def export_profile(profile_id: str, request: Request):
    ctx = request.app.state.ctx
    payload = ctx.profiles.export_profile(profile_id)
    filename = f"{profile_id}.recon.json"
    return JSONResponse(
        content=payload,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
