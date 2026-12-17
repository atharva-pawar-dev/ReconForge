"""Authentication, session cookie, and WebSocket ticket routes."""
from __future__ import annotations

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from ..auth import SESSION_COOKIE_NAME, resolve_effective_client_ip

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(..., min_length=1, max_length=512)


@router.get("/session")
def get_session_status(request: Request) -> dict:
    ctx = request.app.state.ctx
    principal = getattr(request.state, "principal", None)
    return {
        "auth_required": ctx.auth.auth_required,
        "authenticated": principal is not None,
        "role": principal.role if principal else None,
        "method": principal.method if principal else None,
    }


@router.post("/login")
def post_login(req: LoginRequest, request: Request, response: Response):
    ctx = request.app.state.ctx
    if not ctx.auth.auth_required:
        return {"authenticated": True, "auth_required": False, "role": "operator"}

    client_ip = resolve_effective_client_ip(
        request.client.host if request.client else None,
        request.headers,
        trust_proxy_headers=ctx.settings.trust_proxy_headers,
    )
    req_id = getattr(request.state, "request_id", None)
    if not ctx.auth.check_login_rate_limit(client_ip):
        ctx.db.record_audit_event(
            category="auth",
            action="LOGIN_RATE_LIMITED",
            outcome="DENIED",
            actor_role="anonymous",
            client_ip=client_ip,
            request_id=req_id,
        )
        return JSONResponse(
            status_code=429,
            content={"error": {"code": "RATE_LIMITED", "message": "Too many failed authentication attempts. Wait 60 seconds."}},
        )

    role = ctx.auth.verify_raw_token(req.token)
    if not role:
        ctx.auth.record_login_failure(client_ip)
        ctx.db.record_audit_event(
            category="auth",
            action="LOGIN",
            outcome="FAILED",
            actor_role="anonymous",
            client_ip=client_ip,
            request_id=req_id,
        )
        return JSONResponse(
            status_code=401,
            content={"error": {"code": "INVALID_CREDENTIALS", "message": "Invalid operator or viewer token."}},
        )

    ctx.auth.clear_login_failures(client_ip)
    cookie_val = ctx.auth.create_session_cookie(role)
    ctx.db.record_audit_event(
        category="auth",
        action="LOGIN",
        outcome="SUCCESS",
        actor_role=role,
        client_ip=client_ip,
        request_id=req_id,
    )
    is_https = request.url.scheme == "https" or (
        ctx.settings.trust_proxy_headers and request.headers.get("x-forwarded-proto", "").lower() == "https"
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=cookie_val,
        httponly=True,
        samesite="strict",
        secure=is_https,
        path="/",
        max_age=ctx.settings.session_ttl_seconds,
    )
    return {"authenticated": True, "auth_required": True, "role": role}


@router.post("/logout")
def post_logout(request: Request, response: Response) -> dict:
    ctx = request.app.state.ctx
    principal = getattr(request.state, "principal", None)
    ctx.auth.revoke_session(principal)
    client_ip = resolve_effective_client_ip(
        request.client.host if request.client else None,
        request.headers,
        trust_proxy_headers=ctx.settings.trust_proxy_headers,
    )
    ctx.db.record_audit_event(
        category="auth",
        action="LOGOUT",
        outcome="SUCCESS",
        actor_role=principal.role if principal else "anonymous",
        client_ip=client_ip,
        request_id=getattr(request.state, "request_id", None),
    )
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"authenticated": False}


@router.post("/ws-ticket")
def post_ws_ticket(request: Request):
    ctx = request.app.state.ctx
    principal = getattr(request.state, "principal", None)
    if not principal:
        return JSONResponse(
            status_code=401,
            content={"error": {"code": "UNAUTHORIZED", "message": "Authentication required."}},
        )
    ticket = ctx.auth.issue_ws_ticket(principal.role)
    client_ip = resolve_effective_client_ip(
        request.client.host if request.client else None,
        request.headers,
        trust_proxy_headers=ctx.settings.trust_proxy_headers,
    )
    ctx.db.record_audit_event(
        category="auth",
        action="WS_TICKET_ISSUED",
        outcome="SUCCESS",
        actor_role=principal.role,
        client_ip=client_ip,
        request_id=getattr(request.state, "request_id", None),
    )
    return {"ticket": ticket, "expires_in_seconds": 30}
