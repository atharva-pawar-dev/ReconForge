"""Saved profile CRUD and portable `.recon.json` import/export routes."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..auth import resolve_effective_client_ip
from ..schemas import ProfileCreateRequest, ProfileImportRequest, ProfileUpdateRequest


def _audit_profile(request: Request, action: str, profile_id: str) -> None:
    ctx = request.app.state.ctx
    principal = getattr(request.state, "principal", None)
    client_ip = resolve_effective_client_ip(
        request.client.host if request.client else None,
        request.headers,
        trust_proxy_headers=ctx.settings.trust_proxy_headers,
    )
    ctx.db.record_audit_event(
        category="profile",
        action=action,
        outcome="SUCCESS",
        actor_role=principal.role if principal else "operator",
        client_ip=client_ip,
        request_id=getattr(request.state, "request_id", None),
        resource_id=profile_id,
    )

router = APIRouter(prefix="/api/profiles", tags=["profiles"])


@router.get("")
def list_profiles(request: Request) -> dict:
    ctx = request.app.state.ctx
    return {"items": ctx.profiles.list_profiles()}


@router.post("", status_code=201)
def create_profile(req: ProfileCreateRequest, request: Request) -> dict:
    ctx = request.app.state.ctx
    res = ctx.profiles.create_profile(req)
    _audit_profile(request, "PROFILE_CREATED", res["profile_id"])
    return res


@router.post("/import", status_code=201)
def import_profile(req: ProfileImportRequest, request: Request) -> dict:
    ctx = request.app.state.ctx
    res = ctx.profiles.import_profile(req)
    _audit_profile(request, "PROFILE_IMPORTED", res["profile_id"])
    return res


@router.get("/{profile_id}")
def get_profile(profile_id: str, request: Request) -> dict:
    ctx = request.app.state.ctx
    return ctx.profiles.get_profile(profile_id)


@router.put("/{profile_id}")
def update_profile(profile_id: str, req: ProfileUpdateRequest, request: Request) -> dict:
    ctx = request.app.state.ctx
    res = ctx.profiles.update_profile(profile_id, req)
    _audit_profile(request, "PROFILE_UPDATED", profile_id)
    return res


@router.delete("/{profile_id}")
def delete_profile(profile_id: str, request: Request) -> dict:
    ctx = request.app.state.ctx
    ctx.profiles.delete_profile(profile_id)
    _audit_profile(request, "PROFILE_DELETED", profile_id)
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
